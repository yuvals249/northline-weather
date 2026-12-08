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
from northline.api.models import Health, HubInfo, MeasureInfo, Meta, RegionInfo, SnapshotInfo
from northline.config import Config, load_config
from northline.engine import seasons as seasons_mod
from northline.engine.ranking import RankingResult, UnknownGroup, UnknownHazard, UnknownRegion, rank
from northline.snapshot import Snapshot, current_snapshot, open_snapshot

# Ranking groups whose measures are built so far; the all-hazards and single-hazard groups are
# added with the other hazards (T040).
SUPPORTED_GROUPS = ("winter",)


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
        hist_w = seasons_mod.history_winters(cfg)
        hist_y = seasons_mod.history_years(cfg)
        return Meta(
            hubs=[
                HubInfo(
                    id=h.id,
                    name=h.name,
                    state=h.state,
                    station_id=h.active_station_id,
                    station_name=h.active_station_name,
                    station_county=h.active_station_county_name,
                    station_county_fips=h.active_station_county_fips,
                    county_fips=h.county_fips,
                    county_name=h.county_name,
                    zones=list(h.zones),
                    hazards_not_applicable=list(h.hazards_not_applicable),
                    regions=[r.id for r in cfg.regions if h.id in r.hubs],
                )
                for h in cfg.hubs
            ],
            regions=[RegionInfo(id=r.id, name=r.name, source=r.source, hubs=list(r.hubs)) for r in cfg.regions],
            hazards=list(cfg.hazards),
            measures=[
                MeasureInfo(
                    id=m.id,
                    hazard=m.hazard,
                    group=m.group,
                    label=m.label,
                    unit=m.unit,
                    threshold=m.threshold,
                    threshold_unit=m.threshold_unit,
                    period=m.period,
                    source=m.source,
                    report_only=m.report_only,
                )
                for m in cfg.measures
            ],
            ranking_groups=list(SUPPORTED_GROUPS),
            weights={g: dict(sorted(w.items())) for g, w in sorted(cfg.settings.weights.items())},
            windows={
                "default": "history",
                "available": list(seasons_mod.WINDOWS),
                "history_winters": f"{hist_w[0].label} to {hist_w[-1].label}",
                "history_years": f"{hist_y[0].label} to {hist_y[-1].label}",
                "last_winter": seasons_mod.last_winter(cfg).label,
                "in_progress_winter_excluded": seasons_mod.in_progress_winter(cfg).label,
            },
            completeness=cfg.settings.completeness.model_dump(),
            snapshot=SnapshotInfo(
                snapshot_id=snap.snapshot_id, data_as_of=snap.data_as_of, created_utc=snap.manifest.get("created_utc")
            ),
            config_version=cfg.version,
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
        if group not in SUPPORTED_GROUPS:
            raise _not_found(f"unknown ranking group {group!r}", list(SUPPORTED_GROUPS))
        try:
            return rank(cfg, snap, group, region=region, exclude_hazards=exclude, window=window, year=year)
        except UnknownRegion as exc:
            raise _not_found(exc.args[0], [r.id for r in cfg.regions]) from exc
        except UnknownHazard as exc:
            raise _not_found(exc.args[0], list(cfg.hazards)) from exc
        except UnknownGroup as exc:
            raise _not_found(exc.args[0], list(SUPPORTED_GROUPS)) from exc
        except seasons_mod.WindowError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc), "valid": list(seasons_mod.WINDOWS)}) from exc

    return app


def app_from_env() -> FastAPI:
    """Factory for `uvicorn --factory` and `northline serve`."""
    return create_app(
        config_dir=os.environ.get("NORTHLINE_CONFIG", "config"),
        snapshots_root=os.environ.get("NORTHLINE_SNAPSHOTS", "data/snapshots"),
    )
