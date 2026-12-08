"""What the system knows: hubs, regions, measures, windows and the snapshot (`/v1/meta`, tool
`list_hubs_and_regions`). One builder, so the API and the LLM tool return the same thing."""

from __future__ import annotations

from pydantic import BaseModel

from northline.config import Config
from northline.engine import seasons as seasons_mod
from northline.engine.ranking import AVAILABLE_GROUPS
from northline.snapshot import Snapshot


class HubInfo(BaseModel):
    id: str
    name: str
    state: str
    station_id: str
    station_name: str
    station_county: str
    station_county_fips: str
    county_fips: str  # event county (D16)
    county_name: str
    zones: list[str]
    hazards_not_applicable: list[str]
    regions: list[str]


class RegionInfo(BaseModel):
    id: str
    name: str
    source: str
    hubs: list[str]


class MeasureInfo(BaseModel):
    id: str
    hazard: str
    group: str
    label: str
    unit: str
    threshold: float | None
    threshold_unit: str | None
    period: str
    source: str
    report_only: bool


class SnapshotInfo(BaseModel):
    snapshot_id: str
    data_as_of: str
    created_utc: str | None


class Meta(BaseModel):
    hubs: list[HubInfo]
    regions: list[RegionInfo]
    hazards: list[str]
    measures: list[MeasureInfo]
    ranking_groups: list[str]
    weights: dict[str, dict[str, float]]
    windows: dict
    completeness: dict
    snapshot: SnapshotInfo
    config_version: str


def build_meta(cfg: Config, snap: Snapshot) -> Meta:
    hist_w = seasons_mod.history_winters(cfg)
    hist_y = seasons_mod.history_years(cfg)
    return Meta(
        hubs=[
            HubInfo(
                id=h.id,
                name=h.name,
                state=h.state,
                station_id=h.station_id,
                station_name=h.station_name,
                station_county=h.station_county_name,
                station_county_fips=h.station_county_fips,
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
        ranking_groups=list(AVAILABLE_GROUPS),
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
