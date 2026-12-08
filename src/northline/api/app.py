"""FastAPI service: structured endpoints over the engine (contracts/api.md, Principle VIII).

Config and the current snapshot are loaded read-only at startup. Every response with figures
carries snapshot_id, data_as_of and config_version, and contains no timestamps, so the same
request against the same snapshot and config returns byte-identical JSON (SC-001).
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from northline.api.auth import current_user, load_tokens
from northline.api.models import Health
from northline.engine.meta import Meta, build_meta
from northline.config import Config, load_config
from northline.engine import seasons as seasons_mod
from northline.engine.ranking import AVAILABLE_GROUPS, RankingResult, UnknownGroup, UnknownHazard, UnknownRegion, rank
from northline.snapshot import Snapshot, current_snapshot, open_snapshot



def _not_found(error: str, valid: list[str]) -> HTTPException:
    return HTTPException(status_code=404, detail={"error": error, "valid": valid})


def create_app(
    config_dir: str | Path = "config",
    snapshots_root: str | Path = "data/snapshots",
    snapshot_id: str | None = None,
) -> FastAPI:
    cfg = load_config(config_dir)
    snapshot_id = snapshot_id or os.environ.get("NORTHLINE_SNAPSHOT") or current_snapshot(snapshots_root)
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
    app.state.tokens = load_tokens()

    def get_cfg(request: Request) -> Config:
        return request.app.state.config

    def get_snap(request: Request) -> Snapshot:
        return request.app.state.snapshot

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):  # flat JSON errors, as in the contract
        body = exc.detail if isinstance(exc.detail, dict) else {"error": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content=body, headers=getattr(exc, "headers", None))

    @app.get("/healthz", response_model=Health)
    def healthz(cfg: Config = Depends(get_cfg), snap: Snapshot = Depends(get_snap)) -> Health:
        return Health(status="ok", snapshot_id=snap.snapshot_id, data_as_of=snap.data_as_of, config_version=cfg.version)

    @app.get("/v1/meta", response_model=Meta)
    def meta(
        cfg: Config = Depends(get_cfg), snap: Snapshot = Depends(get_snap), user: str = Depends(current_user)
    ) -> Meta:
        return build_meta(cfg, snap)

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
        if group not in AVAILABLE_GROUPS:
            raise _not_found(f"unknown ranking group {group!r}", list(AVAILABLE_GROUPS))
        try:
            return rank(cfg, snap, group, region=region, exclude_hazards=exclude, window=window, year=year)
        except UnknownRegion as exc:
            raise _not_found(exc.args[0], [r.id for r in cfg.regions]) from exc
        except UnknownHazard as exc:
            raise _not_found(exc.args[0], list(cfg.hazards)) from exc
        except UnknownGroup as exc:
            raise _not_found(exc.args[0], list(AVAILABLE_GROUPS)) from exc
        except seasons_mod.WindowError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc), "valid": list(seasons_mod.WINDOWS)}) from exc

    return app


def app_from_env() -> FastAPI:
    """Factory for `uvicorn --factory` and `northline serve`."""
    return create_app(
        config_dir=os.environ.get("NORTHLINE_CONFIG", "config"),
        snapshots_root=os.environ.get("NORTHLINE_SNAPSHOTS", "data/snapshots"),
    )
