"""API response models (contracts/api.md). Figures and rankings reuse the engine models."""

from __future__ import annotations

from pydantic import BaseModel


class Health(BaseModel):
    status: str
    snapshot_id: str
    data_as_of: str
    config_version: str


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


class ErrorBody(BaseModel):
    error: str
    valid: list[str] | None = None
