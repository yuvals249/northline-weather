"""FastAPI service: structured endpoints over the engine, `POST /v1/ask`, the CSV export and the
analyst page (contracts/api.md, Principle VIII).

Config and the current snapshot are loaded read-only at startup. Structured responses carry
snapshot_id, data_as_of and config_version and contain no timestamps, so the same request
against the same snapshot and config returns byte-identical JSON (SC-001). The only write is the
audit log.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from northline.api.auth import current_user
from northline.api.csv_export import ranking_csv
from northline.api.models import Health
from northline.assistant.guard import DailyLimiter, LimitReached, QuestionError, check_question
from northline.assistant.loop import Answer, ConversationStore, UnknownConversation, timed_ask
from northline.assistant.providers.base import LLMProvider, get_provider
from northline.audit import AuditLog
from northline.config import Config, load_config
from northline.env import RuntimeEnv, apply_overrides, read_env
from northline.engine import seasons as seasons_mod
from northline.engine.changes import ChangeReport, NoEarlierSnapshot, UnknownSnapshot, changes
from northline.engine.compare import Comparison, compare
from northline.engine.damage import DamageResult, damage
from northline.engine.explain import Explanation, HubNotInView, explain
from northline.engine.measures import FigureLookup, UnknownHub, UnknownMeasure, available_measures, lookup
from northline.engine.meta import Meta, build_meta
from northline.engine.ranking import RankingResult, groups, UnknownGroup, UnknownHazard, UnknownRegion, rank
from northline.snapshot import Snapshot, current_snapshot, open_snapshot

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
DEFAULT_CONFIG_DIR = Path("config")
DEFAULT_SNAPSHOTS_DIR = Path("data/snapshots")
DEFAULT_AUDIT_DIR = Path("var/audit")

_log = logging.getLogger("uvicorn.error")  # shown in the server console with uvicorn's own lines


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = ""
    conversation_id: str | None = None


def _not_found(error: str, valid: list[str]) -> HTTPException:
    return HTTPException(status_code=404, detail={"error": error, "valid": valid})


def create_app(
    config_dir: str | Path = "config",
    snapshots_root: str | Path = "data/snapshots",
    snapshot_id: str | None = None,
    provider: LLMProvider | None = None,
    audit_dir: str | Path | None = None,
    env: RuntimeEnv | None = None,
) -> FastAPI:
    """`env` (default: read from the environment) supplies the tokens, a pinned snapshot, the
    audit folder and the [llm] and [limits] overrides (D48)."""
    env = read_env() if env is None else env
    cfg = apply_overrides(load_config(config_dir), env)
    pinned = bool(snapshot_id or env.snapshot)
    snapshot_id = snapshot_id or env.snapshot or current_snapshot(snapshots_root)
    if snapshot_id is None:
        raise RuntimeError(f"no data snapshot found in {snapshots_root}; run 'northline refresh' first")
    snap = open_snapshot(Path(snapshots_root) / snapshot_id)

    app = FastAPI(
        title="Northline hub weather risk API",
        version="0.1.0",
        description="Deterministic, sourced weather-risk figures and rankings for Northline's hubs.",
    )
    app.state.config = cfg
    app.state.snapshot = snap
    app.state.snapshots_root = Path(snapshots_root)
    app.state.snapshot_pinned = pinned  # NORTHLINE_SNAPSHOT or an explicit ID: never switch
    app.state.tokens = env.tokens
    app.state.provider = provider  # created from config on first use when not given (tests pass one)
    app.state.conversations = ConversationStore()
    app.state.limiter = DailyLimiter(cfg.settings.limits.max_questions_per_user_per_day)
    app.state.audit = AuditLog(audit_dir or env.audit_dir or DEFAULT_AUDIT_DIR)

    def get_cfg(request: Request) -> Config:
        return request.app.state.config

    def get_snap(request: Request) -> Snapshot:
        """The newest published snapshot (a refresh publishes by atomic rename while the server
        runs); conversations keep the one they started on (FR-036)."""
        state = request.app.state
        if not state.snapshot_pinned:
            newest = current_snapshot(state.snapshots_root)
            if newest and newest != state.snapshot.snapshot_id:
                state.snapshot = open_snapshot(state.snapshots_root / newest)
        return state.snapshot

    def get_llm(request: Request) -> LLMProvider:
        if request.app.state.provider is None:
            request.app.state.provider = get_provider(request.app.state.config)
        return request.app.state.provider

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):  # flat JSON errors, as in the contract
        body = exc.detail if isinstance(exc.detail, dict) else {"error": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content=body, headers=getattr(exc, "headers", None))

    @app.get("/healthz", response_model=Health)
    def healthz(cfg: Config = Depends(get_cfg), snap: Snapshot = Depends(get_snap)) -> Health:
        return Health(status="ok", snapshot_id=snap.snapshot_id, data_as_of=snap.data_as_of, config_version=cfg.version)

    @app.get("/", include_in_schema=False)
    def ui() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html", media_type="text/html")

    @app.get("/app.js", include_in_schema=False)
    def ui_script() -> FileResponse:
        return FileResponse(WEB_DIR / "app.js", media_type="text/javascript")

    # the header mark as the tab icon (browsers asked for /favicon.ico and got a 404)
    @app.get("/favicon.svg", include_in_schema=False)
    def ui_icon() -> FileResponse:
        return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")

    @app.get("/v1/meta", response_model=Meta)
    def meta(
        cfg: Config = Depends(get_cfg), snap: Snapshot = Depends(get_snap), user: str = Depends(current_user)
    ) -> Meta:
        return build_meta(cfg, snap)

    @contextmanager
    def _engine_errors(cfg: Config, group: str | None = None, region: str | None = None) -> Iterator[None]:
        """Unknown names give 404 with the valid values; a bad window or year gives 400."""
        if group is not None and group not in groups(cfg):
            raise _not_found(f"unknown ranking group {group!r}", groups(cfg))
        try:
            yield
        except UnknownHub as exc:
            raise _not_found(exc.args[0], [h.id for h in cfg.hubs]) from exc
        except UnknownMeasure as exc:
            raise _not_found(exc.args[0], available_measures(cfg)) from exc
        except HubNotInView as exc:
            raise _not_found(exc.args[0], list(cfg.region(region).hubs) if region else [h.id for h in cfg.hubs]) from exc
        except UnknownRegion as exc:
            raise _not_found(exc.args[0], [r.id for r in cfg.regions]) from exc
        except UnknownHazard as exc:
            raise _not_found(exc.args[0], list(cfg.hazards)) from exc
        except UnknownGroup as exc:
            raise _not_found(exc.args[0], groups(cfg)) from exc
        except seasons_mod.WindowError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc), "valid": list(seasons_mod.WINDOWS)}) from exc

    def _ranking(cfg: Config, snap: Snapshot, group: str, region, exclude, window, year) -> RankingResult:
        with _engine_errors(cfg, group, region):
            return rank(cfg, snap, group, region=region, exclude_hazards=exclude, window=window, year=year)

    # Registered before /v1/rankings/{group}, which would otherwise take "winter.csv" as a group.
    @app.get("/v1/rankings/{group}.csv", response_class=Response)
    def rankings_csv(
        group: str,
        region: str | None = None,
        exclude: list[str] = Query(default=[]),
        window: str = "history",
        year: int | None = None,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> Response:
        result = _ranking(cfg, snap, group, region, exclude, window, year)
        name = f"northline-{group}-{region or 'all'}-{snap.snapshot_id}.csv"
        return Response(
            ranking_csv(result),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.get("/v1/rankings/{group}", response_model=RankingResult)
    def rankings(
        group: str,
        region: str | None = None,
        exclude: list[str] = Query(default=[]),
        window: str = "history",
        year: int | None = None,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> RankingResult:
        return _ranking(cfg, snap, group, region, exclude, window, year)

    @app.get("/v1/hubs/{hub_id}/figures", response_model=FigureLookup)
    def hub_figures(
        hub_id: str,
        measure: list[str] = Query(default=[]),
        window: str = "history",
        year: int | None = None,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> FigureLookup:
        with _engine_errors(cfg):
            return lookup(cfg, snap, hub_id, measure, window, year)

    @app.get("/v1/compare", response_model=Comparison)
    def compare_route(
        hubs: list[str] = Query(default=[]),
        hazards: list[str] = Query(default=[]),
        window: str = "history",
        year: int | None = None,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> Comparison:
        with _engine_errors(cfg):
            return compare(cfg, snap, hubs, hazards, window, year)

    @app.get("/v1/damage", response_model=DamageResult)
    def damage_route(
        hubs: list[str] = Query(default=[]),
        measures: list[str] = Query(default=[]),
        window: str = "history",
        year: int | None = None,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> DamageResult:
        """Reported damage, separate from every ranking and figure (D11 to D13, D15)."""
        try:
            with _engine_errors(cfg):
                return damage(cfg, snap, hubs, measures, window, year)
        except HTTPException as exc:
            if exc.status_code == 404 and isinstance(exc.detail, dict) and "no damage for measures" in exc.detail["error"]:
                exc.detail["valid"] = list(cfg.settings.damage.measures)
            raise

    @app.get("/v1/changes", response_model=ChangeReport)
    def changes_route(
        hub: str | None = None,
        from_: str | None = Query(default=None, alias="from"),
        to: str | None = None,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> ChangeReport:
        """What changed between two snapshots (US7, D39); default: the previous and the current."""
        try:
            with _engine_errors(cfg):
                return changes(cfg, app.state.snapshots_root, to or snap.snapshot_id, from_, hub)
        except NoEarlierSnapshot as exc:
            raise HTTPException(status_code=404, detail={"error": exc.args[0]}) from exc
        except UnknownSnapshot as exc:
            raise _not_found(exc.args[0], exc.valid) from exc

    @app.get("/v1/explain", response_model=Explanation)
    def explain_route(
        hub: str,
        other: str | None = None,
        group: str = "winter",
        region: str | None = None,
        exclude: list[str] = Query(default=[]),
        window: str = "history",
        year: int | None = None,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> Explanation:
        with _engine_errors(cfg, group, region):
            return explain(cfg, snap, hub, other, group, region, exclude, window, year)

    @app.post("/v1/ask", response_model=Answer)
    def ask(
        body: AskRequest,
        request: Request,
        cfg: Config = Depends(get_cfg),
        snap: Snapshot = Depends(get_snap),
        user: str = Depends(current_user),
    ) -> Answer:
        try:
            question = check_question(cfg, body.question)
        except QuestionError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        state = request.app.state
        try:
            conv = state.conversations.get_or_create(body.conversation_id, user, snap)
        except UnknownConversation as exc:
            raise HTTPException(status_code=404, detail={"error": "unknown conversation; start a new one"}) from exc
        try:
            state.limiter.take(user)
        except LimitReached as exc:
            raise HTTPException(status_code=429, detail={"error": str(exc)}) from exc
        # D57: a line when a question starts, so a question still waiting on the model is visible
        # (uvicorn's access line and the audit line are written only when it ends)
        _log.info("ask started: user %s, conversation %s", user, conv.id)
        outcome, latency_ms = timed_ask(cfg, get_llm(request), conv, question, snap.snapshot_id)
        a = outcome.answer
        state.audit.write(
            {
                "user_id": user,
                "conversation_id": a.conversation_id,
                "question": question,
                "narrative": a.narrative,
                "narrative_source": a.narrative_source,
                "narrative_reason": a.narrative_reason,  # D59
                "narrative_basis": a.narrative_basis,  # D59 amended
                "tool_calls": outcome.tool_calls,
                "guard": a.guard.model_dump(),
                "refused": a.refused,
                "refusal_reason": a.refusal_reason,
                "provider_error": outcome.provider_error,
                "provider_retries": outcome.provider_retries,
                "provider": a.provider,
                "model": a.model,
                "usage": {**vars(outcome.usage), "model_requests": outcome.model_requests},
                "snapshot_id": a.snapshot_id,
                "config_version": a.config_version,
                "latency_ms": latency_ms,
                # D56: the model's text when the guard replaced it, so a false positive can be
                # diagnosed; when it is used it equals the narrative above
                **({"model_text": outcome.model_text} if a.guard.replaced else {}),
            }
        )
        return a

    return app


def app_from_env() -> FastAPI:
    """Factory for `uvicorn --factory`; `northline serve` adds the startup checks (D49)."""
    env = read_env()
    return create_app(
        config_dir=env.config or DEFAULT_CONFIG_DIR, snapshots_root=env.snapshots or DEFAULT_SNAPSHOTS_DIR, env=env
    )
