"""Load and validate the TOML configuration (config/settings.toml and config/hubs.toml).

Every value Northline could change (hubs, regions, thresholds, weights, windows, completeness
rule, damage settings, limits, LLM settings) lives in these two files, so changing them never
needs a code change (Principle XI). The configuration version is a hash of what affects the
data and the scores (both files without the model and server settings, D60) and is shown with
every answer.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

US_POSTAL_CODES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH "
    "NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split()
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------- hubs.toml


class BackupStation(_Frozen):
    """A nearby station whose values fill only the days the hub's station has no valid value,
    for the listed elements (decision D29)."""

    station_id: str
    station_name: str
    station_county_fips: str = Field(pattern=r"^\d{5}$")
    station_county_name: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    distance_km: float = Field(gt=0)
    elements: tuple[Literal["SNOW", "TMIN", "TMAX"], ...] = Field(min_length=1)


class Hub(_Frozen):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    state: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    station_id: str
    station_name: str
    station_county_fips: str = Field(pattern=r"^\d{5}$")  # county the station lies in
    station_county_name: str
    county_fips: str = Field(pattern=r"^\d{5}$")  # event area: the city center's county (D16)
    county_name: str
    zones: tuple[str, ...] = ()
    wfo: str = Field(pattern=r"^[A-Z]{3}$")  # the NWS office that writes the hub's Storm Events records (D31)
    hazards_not_applicable: tuple[str, ...] = ()
    not_applicable_reasons: dict[str, str] = {}  # hazard -> why it does not apply (shown with the figure)
    backup_station: BackupStation | None = None

    @field_validator("state")
    @classmethod
    def _state_is_postal_code(cls, v: str) -> str:
        if v not in US_POSTAL_CODES:
            raise ValueError(f"state {v!r} is not a US postal code")
        return v


class Region(_Frozen):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: str
    source: str
    hubs: tuple[str, ...]


class HubsFile(_Frozen):
    hubs: tuple[Hub, ...]
    regions: tuple[Region, ...] = ()


# ------------------------------------------------------------ settings.toml


class Windows(_Frozen):
    winter_months: tuple[int, ...]
    history_seasons: int = Field(gt=0)
    last_complete_winter: str = Field(pattern=r"^\d{4}-\d{2}$")
    last_calendar_year: int

    @field_validator("winter_months")
    @classmethod
    def _months_valid(cls, v: tuple[int, ...]) -> tuple[int, ...]:
        if not v or any(m < 1 or m > 12 for m in v):
            raise ValueError("winter_months must be months 1-12")
        return v

    @property
    def last_winter_start_year(self) -> int:
        return int(self.last_complete_winter[:4])


class Completeness(_Frozen):
    min_day_share_per_season: float = Field(gt=0, le=1)
    min_season_share: float = Field(gt=0, le=1)
    event_lag_months: int = Field(ge=0)


class Measure(_Frozen):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    hazard: str
    group: Literal["winter", "other"]
    kind: Literal["station", "events", "hurricane"]
    period: Literal["winter", "calendar_year"]
    unit: str = Field(min_length=1)
    label: str
    source: str = Field(min_length=1)
    element: Literal["SNOW", "TMIN", "TMAX"] | None = None
    op: Literal[">=", "<="] | None = None
    threshold: float | None = None
    threshold_unit: str | None = None
    event_types: tuple[str, ...] = ()
    radius_nmi: float | None = Field(default=None, gt=0)  # hurricane measures (D7)
    report_only: bool = False

    @model_validator(mode="after")
    def _kind_fields(self) -> "Measure":
        if self.kind == "station":
            if self.element is None or self.op is None or self.threshold is None or not self.threshold_unit:
                raise ValueError(
                    f"measure {self.id}: station measures need element, op, threshold and threshold_unit"
                )
        if self.kind == "events" and not self.event_types:
            raise ValueError(f"measure {self.id}: event measures need event_types")
        if self.kind == "hurricane" and (self.radius_nmi is None or self.threshold is None or self.op != ">="):
            raise ValueError(f"measure {self.id}: hurricane measures need radius_nmi, threshold (kt) and op '>='")
        return self


class HurricaneDamage(_Frozen):
    event_types: tuple[str, ...] = Field(min_length=1)
    match_days_before: int = Field(ge=0)
    match_days_after: int = Field(ge=0)


class Damage(_Frozen):
    measures: tuple[str, ...]
    label: str = Field(min_length=1)
    notes: dict[str, str] = {}
    station_days: dict[str, tuple[str, ...]] = {}
    hurricanes: HurricaneDamage


class Limits(_Frozen):
    max_question_chars: int = Field(gt=0)
    max_questions_per_user_per_day: int = Field(gt=0)


# D57: the most a user waits. Config may lower the limits, never raise them: a value above these
# is rejected at load, not capped silently, so the value in config is the value used.
MAX_REQUEST_SECONDS = 30
MAX_QUESTION_SECONDS = 60


class LLM(_Frozen):
    provider: str
    model: str
    reasoning_effort: str
    base_url: str
    api_key_env: str
    timeout_seconds: float = Field(gt=0, le=MAX_REQUEST_SECONDS)  # one model request
    question_budget_seconds: float = Field(gt=0, le=MAX_QUESTION_SECONDS)  # all of one question's requests
    max_requests_per_question: int = Field(gt=0)

    @model_validator(mode="after")
    def _request_fits_the_question(self) -> LLM:
        if self.timeout_seconds > self.question_budget_seconds:
            raise ValueError(
                f"timeout_seconds ({self.timeout_seconds:g}) must not exceed question_budget_seconds "
                f"({self.question_budget_seconds:g})"
            )
        return self


class Sources(_Frozen):
    ghcn_daily_base_url: str
    ghcn_stations_url: str
    storm_events_base_url: str
    hurdat2_base_url: str


class ReportingChange(_Frozen):
    """D65: a known change in how a hub's records of one measure were reported, from a check of
    the data (docs/design.md section 10). Shown with every figure of that hub and measure whose
    window reaches `start_year`; it changes no count and no score."""

    hub: str
    measure: str
    start_year: int
    note: str = Field(min_length=1)
    source: str = Field(min_length=1)


class SettingsFile(_Frozen):
    windows: Windows
    completeness: Completeness
    measures: tuple[Measure, ...]
    weights: dict[str, dict[str, float]]
    damage: Damage
    limits: Limits
    llm: LLM
    sources: Sources
    reporting_changes: tuple[ReportingChange, ...] = ()


# ------------------------------------------------------------------ Config


class Config(_Frozen):
    settings: SettingsFile
    hubs_file: HubsFile
    version: str

    # convenient accessors
    @property
    def hubs(self) -> tuple[Hub, ...]:
        return self.hubs_file.hubs

    @property
    def regions(self) -> tuple[Region, ...]:
        return self.hubs_file.regions

    @property
    def measures(self) -> tuple[Measure, ...]:
        return self.settings.measures

    def hub(self, hub_id: str) -> Hub:
        for h in self.hubs:
            if h.id == hub_id:
                return h
        raise KeyError(hub_id)

    def region(self, region_id: str) -> Region:
        for r in self.regions:
            if r.id == region_id:
                return r
        raise KeyError(region_id)

    def measure(self, measure_id: str) -> Measure:
        for m in self.measures:
            if m.id == measure_id:
                return m
        raise KeyError(measure_id)

    @property
    def hazards(self) -> tuple[str, ...]:
        seen: list[str] = []
        for m in self.measures:
            if m.hazard not in seen:
                seen.append(m.hazard)
        return tuple(seen)

    @model_validator(mode="after")
    def _cross_checks(self) -> "Config":
        hub_ids = [h.id for h in self.hubs]
        if len(hub_ids) != len(set(hub_ids)):
            raise ValueError("hub IDs must be unique")
        hazards = set(self.hazards)
        for h in self.hubs:
            unknown = set(h.hazards_not_applicable) - hazards
            if unknown:
                raise ValueError(f"hub {h.id}: unknown hazards in hazards_not_applicable: {sorted(unknown)}")
            stray = set(h.not_applicable_reasons) - set(h.hazards_not_applicable)
            if stray:
                raise ValueError(f"hub {h.id}: not_applicable_reasons for applicable hazards: {sorted(stray)}")
            if h.backup_station and h.backup_station.station_id == h.station_id:
                raise ValueError(f"hub {h.id}: backup_station is the hub's own station")
        region_ids = [r.id for r in self.regions]
        if len(region_ids) != len(set(region_ids)):
            raise ValueError("region IDs must be unique")
        for r in self.regions:
            if not r.hubs:
                raise ValueError(f"region {r.id} has no hubs")
            unknown = set(r.hubs) - set(hub_ids)
            if unknown:
                raise ValueError(f"region {r.id} names unknown hubs: {sorted(unknown)}")
        measure_ids = [m.id for m in self.measures]
        if len(measure_ids) != len(set(measure_ids)):
            raise ValueError("measure IDs must be unique")
        by_id = {m.id: m for m in self.measures}
        for group, weights in self.settings.weights.items():
            if not weights:
                raise ValueError(f"weights.{group} is empty")
            for mid, w in weights.items():
                if mid not in by_id:
                    raise ValueError(f"weights.{group} names unknown measure {mid!r}")
                if group != "all" and by_id[mid].group != group:
                    raise ValueError(f"weights.{group}: measure {mid!r} is in group {by_id[mid].group!r}")
                if w < 0:
                    raise ValueError(f"weights.{group}.{mid} is negative")
            if all(w == 0 for w in weights.values()):
                raise ValueError(f"weights.{group} are all zero")
        d = self.settings.damage
        for mid in (*d.measures, *d.notes.keys(), *d.station_days.keys()):
            if mid not in by_id:
                raise ValueError(f"damage settings name unknown measure {mid!r}")
        for mid, types in d.station_days.items():
            if not types:
                raise ValueError(f"damage.station_days.{mid} is empty")
            if by_id[mid].kind != "station":
                raise ValueError(f"damage.station_days.{mid} must name a station measure")
        seen_changes = set()
        for rc in self.settings.reporting_changes:
            if rc.hub not in hub_ids:
                raise ValueError(f"reporting_changes names unknown hub {rc.hub!r}")
            if rc.measure not in by_id:
                raise ValueError(f"reporting_changes names unknown measure {rc.measure!r}")
            if (rc.hub, rc.measure) in seen_changes:
                raise ValueError(f"reporting_changes has two entries for {rc.hub} {rc.measure}")
            seen_changes.add((rc.hub, rc.measure))
        return self

    def reporting_change(self, hub_id: str, measure_id: str) -> "ReportingChange | None":
        return next(
            (rc for rc in self.settings.reporting_changes if rc.hub == hub_id and rc.measure == measure_id), None
        )


# D60: model and server settings; they change neither the data nor what an answer shows, so they
# are not in config.version and changing one never forces a snapshot rebuild. Every other table
# is, including notes shown with figures (damage.notes, reporting_changes, D65): two answers with
# the same version never differ by a note.
RUNTIME_TABLES = ("llm", "limits")


def version_of(settings: dict, hubs: dict) -> str:
    """D60: the version of parsed settings and hubs content, without RUNTIME_TABLES."""
    kept = {k: v for k, v in settings.items() if k not in RUNTIME_TABLES}
    canonical = json.dumps({"settings": kept, "hubs": hubs}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def config_version(settings_bytes: bytes, hubs_bytes: bytes) -> str:
    """First 12 hex characters of SHA-256 over the parsed content of both files, without
    RUNTIME_TABLES, as canonical JSON (D60): comments and layout do not change it."""
    return version_of(tomllib.loads(settings_bytes.decode("utf-8")), tomllib.loads(hubs_bytes.decode("utf-8")))


def load_config(config_dir: str | Path = "config") -> Config:
    """Load, validate and version the configuration in `config_dir`."""
    config_dir = Path(config_dir)
    settings_bytes = (config_dir / "settings.toml").read_bytes()
    hubs_bytes = (config_dir / "hubs.toml").read_bytes()
    settings = SettingsFile.model_validate(tomllib.loads(settings_bytes.decode("utf-8")))
    hubs_file = HubsFile.model_validate(tomllib.loads(hubs_bytes.decode("utf-8")))
    return Config(
        settings=settings,
        hubs_file=hubs_file,
        version=config_version(settings_bytes, hubs_bytes),
    )
