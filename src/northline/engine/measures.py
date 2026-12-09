"""Per hub, measure and season counts with coverage, from the snapshot (FR-006, FR-017-FR-020).

Station measures count days whose valid value crosses the threshold; a NULL is never counted.
Event measures count event days: distinct begin dates with at least one matching record (D14),
listing every record ID. Hurricane measures count HURDAT2 hits (storms whose center came within
the configured radius at hurricane strength, D7), listing every storm ID; a year counts if the
HURDAT2 file covers it. A season counts toward the average only if it meets the completeness
rule; a hub's figure is insufficient data if too few seasons count. Nothing here estimates or
fills a gap.
"""

from __future__ import annotations

import calendar
import operator
import statistics
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel

from northline.config import Config, Hub, Measure
from northline.engine.seasons import Season, WindowError, describe_periods, periods_for, window_alternatives
from northline.snapshot import Snapshot

Status = Literal["ok", "insufficient_data", "not_applicable", "no_events_recorded"]
_OPS = {">=": operator.ge, "<=": operator.le}
EVENT_COVERAGE_NOTE = "A missing event report cannot be detected; years with no record show as no events recorded."
HURRICANE_COVERAGE_NOTE = (
    "Years covered by the HURDAT2 file in use; a year with no hit shows as no hits recorded. Hits are "
    "computed from the best track, not reported."
)


class Period(BaseModel):
    start: str
    end: str
    label: str
    kind: Literal["winter", "calendar_year", "snow_season"]
    seasons: int  # how many seasons or years the figure averages over
    description: str  # the window in words with exact dates (FR-005)


class SeasonValue(BaseModel):
    season: str
    value: int | None  # days or event days in that season; None when the season does not count
    counted: bool
    valid_days: int | None = None
    expected_days: int | None = None
    loaded: bool | None = None


class OfficeGaps(BaseModel):
    """Months in the window in which the hub's NWS office has no Storm Events records of any type
    or area (D31): such a month may be missing from the database or may have been quiet."""

    wfo: str
    months: list[str]  # YYYY-MM
    months_in_window: int
    # context, not a verdict (D35): the office's median record count for that calendar month over
    # every loaded year; a high number makes a lost month likely, 0 or 1 a quiet one
    usual_records: dict[str, float] = {}


class Coverage(BaseModel):
    share: float
    seasons_used: int
    seasons_total: int
    valid_days: int | None = None
    expected_days: int | None = None
    missing_days: int | None = None  # station measures: days with no valid value, never read as 0
    years_loaded: int | None = None
    years_expected: int | None = None
    years_from: Literal["storm_events", "hurdat2"] | None = None  # event measures: which dataset's years (D59)
    office_gaps: OfficeGaps | None = None  # Storm Events figures (D31)
    note: str | None = None


class StormRef(BaseModel):
    storm_id: str  # HURDAT2 ID, for example AL092008
    name: str
    hit_date: str  # UTC date of the closest qualifying approach


class BackupUse(BaseModel):
    """The backup station that filled days the hub's station left blank (D29)."""

    station_id: str
    station_name: str
    station_county: str
    distance_km: float
    days_filled: int  # days in the window taken from the backup station


class Source(BaseModel):
    dataset: str
    station_id: str | None = None
    station_name: str | None = None
    element: str | None = None
    area: str | None = None
    event_types: list[str] | None = None
    record_ids: list[int] | None = None
    storms: list[StormRef] | None = None  # HURDAT2 storms counted as hits (hurricanes)
    rule: str | None = None  # the hit rule (hurricanes)
    backup_station: BackupUse | None = None  # station measures with a backup station (D29)
    reason: str | None = None  # not applicable: why, from config
    url: str | None = None


class Location(BaseModel):
    """Where a hub's figures come from (D16): the station and the event county, always both."""

    station_id: str
    station_name: str
    station_county: str
    station_county_fips: str
    event_county: str
    event_county_fips: str
    event_zone_names: int
    note: str | None = None  # set when the station lies outside the event county


def location(hub: Hub) -> Location:
    outside = hub.station_county_fips != hub.county_fips
    return Location(
        station_id=hub.station_id,
        station_name=hub.station_name,
        station_county=hub.station_county_name,
        station_county_fips=hub.station_county_fips,
        event_county=hub.county_name,
        event_county_fips=hub.county_fips,
        event_zone_names=len(hub.zones),
        note=(
            f"The station is in {hub.station_county_name}; storm event records are for "
            f"{hub.county_name}, the county containing the city center (decision D16)."
            if outside
            else None
        ),
    )


class Definition(BaseModel):
    label: str
    unit: str
    threshold: float | None = None
    threshold_unit: str | None = None
    op: str | None = None
    source: str


class Figure(BaseModel):
    hub_id: str
    measure_id: str
    value: float | None
    status: Status
    flags: list[str]
    unit: str
    period: Period
    coverage: Coverage | None
    source: Source
    location: Location
    definition: Definition
    seasons: list[SeasonValue]
    snapshot_id: str
    data_as_of: str
    config_version: str
    # D65: a known change in how this hub's records of this measure were reported, when the
    # figure's window reaches its start year; the value, status and every count are unchanged
    reporting_change: ReportingChangeNote | None = None


class ReportingChangeNote(BaseModel):
    start_year: int
    note: str
    source: str


# ------------------------------------------------------------------ snapshot reads (cached)


@lru_cache(maxsize=256)
def _station_series(snapshot: Snapshot, station_id: str, element: str) -> dict[date, float | None]:
    rows = snapshot.conn.execute(
        "SELECT date, value FROM daily_obs WHERE station_id = ? AND element = ? ORDER BY date",
        (station_id, element),
    ).fetchall()
    return {date.fromisoformat(d): v for d, v in rows}


@lru_cache(maxsize=256)
def _merged_series(
    snapshot: Snapshot, station_id: str, backup_id: str, element: str
) -> tuple[dict[date, float | None], frozenset[date]]:
    primary = _station_series(snapshot, station_id, element)
    backup = _station_series(snapshot, backup_id, element)
    merged = dict(primary)
    filled = set()
    for d, v in backup.items():
        if v is not None and merged.get(d) is None:
            merged[d] = v
            filled.add(d)
    return merged, frozenset(filled)


def hub_series(snapshot: Snapshot, hub: Hub, element: str) -> tuple[dict[date, float | None], frozenset[date]]:
    """The hub's daily values for one element and the days filled from its backup station (D29):
    the hub's station first; the backup only on days the station has no valid value."""
    bk = hub.backup_station
    if bk is None or element not in bk.elements:
        return _station_series(snapshot, hub.station_id, element), frozenset()
    return _merged_series(snapshot, hub.station_id, bk.station_id, element)


@lru_cache(maxsize=64)
def _office_zero_months(snapshot: Snapshot, wfo: str) -> frozenset[str]:
    rows = snapshot.conn.execute("SELECT month FROM office_months WHERE wfo = ? AND records = 0", (wfo,)).fetchall()
    return frozenset(r[0] for r in rows)


@lru_cache(maxsize=64)
def _office_usual(snapshot: Snapshot, wfo: str) -> dict[str, float]:
    """Median records per calendar month ("01" to "12") over every loaded year of the office."""
    by_month: dict[str, list[int]] = defaultdict(list)
    for month, n in snapshot.conn.execute("SELECT month, records FROM office_months WHERE wfo = ?", (wfo,)):
        by_month[month[5:]].append(n)
    return {m: float(statistics.median(v)) for m, v in by_month.items()}


@lru_cache(maxsize=64)
def _office_covered_months(snapshot: Snapshot, wfo: str) -> frozenset[str]:
    rows = snapshot.conn.execute("SELECT month FROM office_months WHERE wfo = ?", (wfo,)).fetchall()
    return frozenset(r[0] for r in rows)


def office_gaps(snapshot: Snapshot, hub: Hub, periods: list[Season]) -> OfficeGaps:
    """Months of the window (loaded years only) with no records at all from the hub's office."""
    zero, covered = _office_zero_months(snapshot, hub.wfo), _office_covered_months(snapshot, hub.wfo)
    months = []
    for s in periods:
        d = date(s.start.year, s.start.month, 1)
        while d <= s.end:
            months.append(f"{d.year}-{d.month:02d}")
            d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    in_window = [m for m in months if m in covered]
    gaps = [m for m in in_window if m in zero]
    usual = _office_usual(snapshot, hub.wfo)
    return OfficeGaps(
        wfo=hub.wfo, months=gaps, months_in_window=len(in_window), usual_records={m: usual[m[5:]] for m in gaps}
    )


def office_gap_note(g: OfficeGaps) -> str | None:
    if not g.months:
        return None
    return (
        f"NWS office {g.wfo} has no Storm Events records of any kind in {len(g.months)} of {g.months_in_window} "
        "months in this window (listed in office_gaps); such a month may be missing from the database or may "
        "have been quiet, so a 0 there is not confirmed."
    )


@lru_cache(maxsize=256)
def _hub_events(snapshot: Snapshot, hub_id: str, event_types: tuple[str, ...]) -> tuple[tuple[int, date], ...]:
    marks = ",".join("?" for _ in event_types)
    rows = snapshot.conn.execute(
        f"SELECT event_id, begin_date FROM events WHERE hub_id = ? AND event_type IN ({marks})"
        " ORDER BY begin_date, event_id",
        (hub_id, *event_types),
    ).fetchall()
    return tuple((int(eid), date.fromisoformat(b)) for eid, b in rows)


@lru_cache(maxsize=64)
def _hub_hits(snapshot: Snapshot, hub_id: str) -> tuple[tuple[str, str, date], ...]:
    rows = snapshot.conn.execute(
        "SELECT storm_id, storm_name, hit_time FROM hurricane_hits WHERE hub_id = ? ORDER BY hit_time, storm_id",
        (hub_id,),
    ).fetchall()
    return tuple((sid, name, date.fromisoformat(t[:10])) for sid, name, t in rows)


def hurdat2_years(snapshot: Snapshot) -> tuple[int, int] | None:
    h = snapshot.manifest.get("sources", {}).get("hurdat2")
    return (int(h["first_year"]), int(h["last_year"])) if h else None


@lru_cache(maxsize=16)
def _loaded_years(snapshot: Snapshot) -> frozenset[int]:
    rows = snapshot.conn.execute("SELECT year FROM event_years WHERE loaded = 1").fetchall()
    return frozenset(int(r[0]) for r in rows)


def snapshot_date(snapshot: Snapshot) -> date:
    created = snapshot.manifest.get("created_utc") or snapshot.manifest["data_as_of"]
    return date.fromisoformat(created[:10])


def _months_before(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + (d.month - 1) - months, 12)
    m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


# ------------------------------------------------------------------------------- figures


def _common(cfg: Config, snapshot: Snapshot, hub: Hub, measure: Measure, periods: list[Season]) -> dict:
    return {
        "hub_id": hub.id,
        "measure_id": measure.id,
        "unit": measure.unit,
        "period": Period(
            start=periods[0].start.isoformat(),
            end=periods[-1].end.isoformat(),
            label=periods[0].label if len(periods) == 1 else f"{periods[0].label} to {periods[-1].label}",
            kind=periods[0].kind,
            seasons=len(periods),
            description=describe_periods(periods),
        ),
        "definition": Definition(
            label=measure.label,
            unit=measure.unit,
            threshold=measure.threshold,
            threshold_unit=measure.threshold_unit,
            op=measure.op,
            source=measure.source,
        ),
        "location": location(hub),
        "snapshot_id": snapshot.snapshot_id,
        "data_as_of": snapshot.data_as_of,
        "config_version": cfg.version,
    }


def _status_and_value(cfg: Config, counted_values: list[int], total: int) -> tuple[Status, float | None]:
    if total == 0 or len(counted_values) / total < cfg.settings.completeness.min_season_share:
        return "insufficient_data", None
    return "ok", sum(counted_values) / len(counted_values)


def station_figure(cfg: Config, snapshot: Snapshot, hub: Hub, measure: Measure, periods: list[Season]) -> Figure:
    series, filled = hub_series(snapshot, hub, measure.element)
    test = _OPS[measure.op]
    min_share = cfg.settings.completeness.min_day_share_per_season
    seasons: list[SeasonValue] = []
    counted_values: list[int] = []
    valid_total = expected_total = days_filled = 0
    for s in periods:
        valid = hits = 0
        for day in _days(s):
            v = series.get(day)
            if v is not None:
                valid += 1
                days_filled += day in filled
                if test(v, measure.threshold):
                    hits += 1
        expected = s.expected_days
        valid_total += valid
        expected_total += expected
        counted = expected > 0 and valid / expected >= min_share
        if counted:
            counted_values.append(hits)
        seasons.append(
            SeasonValue(season=s.label, value=hits if counted else None, counted=counted, valid_days=valid, expected_days=expected)
        )
    status, value = _status_and_value(cfg, counted_values, len(periods))
    station_meta = snapshot.manifest.get("sources", {}).get("ghcn_daily", {}).get("stations", {}).get(hub.station_id, {})
    bk = hub.backup_station
    backup = (
        BackupUse(
            station_id=bk.station_id,
            station_name=bk.station_name,
            station_county=bk.station_county_name,
            distance_km=bk.distance_km,
            days_filled=days_filled,
        )
        if bk is not None and measure.element in bk.elements
        else None
    )
    return Figure(
        **_common(cfg, snapshot, hub, measure, periods),
        value=value,
        status=status,
        flags=[],
        coverage=Coverage(
            share=round(valid_total / expected_total, 4) if expected_total else 0.0,
            seasons_used=len(counted_values),
            seasons_total=len(periods),
            valid_days=valid_total,
            expected_days=expected_total,
            missing_days=expected_total - valid_total,
        ),
        source=Source(
            dataset="NOAA GHCN-Daily",
            station_id=hub.station_id,
            station_name=hub.station_name,
            element=measure.element,
            backup_station=backup,
            url=station_meta.get("url"),
        ),
        seasons=seasons,
    )


def _days(s: Season):
    d = s.start
    while d <= s.end:
        yield d
        d += timedelta(1)


def event_figure(cfg: Config, snapshot: Snapshot, hub: Hub, measure: Measure, periods: list[Season]) -> Figure:
    events = _hub_events(snapshot, hub.id, tuple(measure.event_types))
    loaded = _loaded_years(snapshot)
    seasons: list[SeasonValue] = []
    counted_values: list[int] = []
    record_ids: list[int] = []
    years_expected = sorted({y for s in periods for y in s.years})
    for s in periods:
        is_loaded = all(y in loaded for y in s.years)
        in_season = [(eid, d) for eid, d in events if s.contains(d)]
        days = len({d for _, d in in_season})
        if is_loaded:
            counted_values.append(days)
            record_ids.extend(eid for eid, _ in in_season)
        seasons.append(SeasonValue(season=s.label, value=days if is_loaded else None, counted=is_loaded, loaded=is_loaded))
    status, value = _status_and_value(cfg, counted_values, len(periods))
    if status == "ok" and sum(counted_values) == 0:
        status = "no_events_recorded"
    flags = []
    lag = cfg.settings.completeness.event_lag_months
    if periods[-1].end > _months_before(snapshot_date(snapshot), lag):
        flags.append("recent_period_incomplete")
    years_loaded = sum(1 for y in years_expected if y in loaded)
    gaps = office_gaps(snapshot, hub, [s for s in periods if all(y in loaded for y in s.years)])
    if gaps.months:
        flags.append("office_months_without_records")
    area = f"{hub.county_name} (FIPS {hub.county_fips})" + (
        f" and its {len(hub.zones)} NWS forecast zone names" if hub.zones else ""
    )
    return Figure(
        **_common(cfg, snapshot, hub, measure, periods),
        value=value,
        status=status,
        flags=flags,
        coverage=Coverage(
            share=round(years_loaded / len(years_expected), 4) if years_expected else 0.0,
            seasons_used=len(counted_values),
            seasons_total=len(periods),
            years_loaded=years_loaded,
            years_expected=len(years_expected),
            years_from="storm_events",
            office_gaps=gaps,
            note=" ".join(n for n in (EVENT_COVERAGE_NOTE, office_gap_note(gaps)) if n),
        ),
        source=Source(
            dataset="NOAA Storm Events",
            area=area,
            event_types=list(measure.event_types),
            record_ids=sorted(record_ids),
        ),
        seasons=seasons,
    )


def hurricane_figure(cfg: Config, snapshot: Snapshot, hub: Hub, measure: Measure, periods: list[Season]) -> Figure:
    hits = _hub_hits(snapshot, hub.id)
    covered = hurdat2_years(snapshot)
    seasons: list[SeasonValue] = []
    counted_values: list[int] = []
    storms: list[StormRef] = []
    years_expected = sorted({y for s in periods for y in s.years})
    for s in periods:
        is_loaded = covered is not None and all(covered[0] <= y <= covered[1] for y in s.years)
        in_season = [StormRef(storm_id=sid, name=name, hit_date=d.isoformat()) for sid, name, d in hits if s.contains(d)]
        if is_loaded:
            counted_values.append(len(in_season))
            storms.extend(in_season)
        seasons.append(
            SeasonValue(season=s.label, value=len(in_season) if is_loaded else None, counted=is_loaded, loaded=is_loaded)
        )
    status, value = _status_and_value(cfg, counted_values, len(periods))
    if status == "ok" and sum(counted_values) == 0:
        status = "no_events_recorded"
    years_loaded = sum(1 for y in years_expected if covered and covered[0] <= y <= covered[1])
    h = snapshot.manifest.get("sources", {}).get("hurdat2", {})
    return Figure(
        **_common(cfg, snapshot, hub, measure, periods),
        value=value,
        status=status,
        flags=[],
        coverage=Coverage(
            share=round(years_loaded / len(years_expected), 4) if years_expected else 0.0,
            seasons_used=len(counted_values),
            seasons_total=len(periods),
            years_loaded=years_loaded,
            years_expected=len(years_expected),
            years_from="hurdat2",
            note=HURRICANE_COVERAGE_NOTE,
        ),
        source=Source(
            dataset="NHC HURDAT2 Atlantic best track",
            station_id=hub.station_id,
            station_name=hub.station_name,
            storms=storms,
            rule=(
                f"center within {measure.radius_nmi:g} nmi of the station at {measure.threshold:g} "
                f"{measure.threshold_unit} or more, hourly positions between best-track fixes"
            ),
            url=h.get("url"),
        ),
        seasons=seasons,
    )


def not_applicable_figure(cfg: Config, snapshot: Snapshot, hub: Hub, measure: Measure, periods: list[Season]) -> Figure:
    return Figure(
        **_common(cfg, snapshot, hub, measure, periods),
        value=None,
        status="not_applicable",
        flags=[],
        coverage=None,
        source=Source(
            dataset="configuration",
            area="hazards_not_applicable in config/hubs.toml",
            reason=hub.not_applicable_reasons.get(measure.hazard),
        ),
        seasons=[],
    )


def figure(cfg: Config, snapshot: Snapshot, hub_id: str, measure_id: str, window: str = "history", year: int | None = None) -> Figure:
    """The figure for one hub and measure over a window."""
    hub = cfg.hub(hub_id)
    measure = cfg.measure(measure_id)
    periods = periods_for(cfg, measure, window, year)
    if measure.hazard in hub.hazards_not_applicable:
        return not_applicable_figure(cfg, snapshot, hub, measure, periods)
    if measure.kind == "station":
        fig = station_figure(cfg, snapshot, hub, measure, periods)
    elif measure.kind == "events":
        fig = event_figure(cfg, snapshot, hub, measure, periods)
    else:
        fig = hurricane_figure(cfg, snapshot, hub, measure, periods)
    rc = cfg.reporting_change(hub_id, measure_id)
    if rc is not None and periods[-1].end.year >= rc.start_year:
        fig = fig.model_copy(update={"reporting_change": ReportingChangeNote(start_year=rc.start_year, note=rc.note, source=rc.source)})
    return fig


def figures_by_hub(cfg: Config, snapshot: Snapshot, measure_ids: list[str], window: str = "history", year: int | None = None) -> dict[str, dict[str, Figure]]:
    out: dict[str, dict[str, Figure]] = defaultdict(dict)
    for hub in cfg.hubs:
        for mid in measure_ids:
            out[hub.id][mid] = figure(cfg, snapshot, hub.id, mid, window, year)
    return dict(out)


# -------------------------------------------------------------------------------- lookups

# Measure kinds whose figures are built (all of them since T040).
AVAILABLE_KINDS: tuple[str, ...] = ("station", "events", "hurricane")


class UnknownHub(KeyError):
    """`hubs`: the names that are not hubs (D59 amended: callers read this, never the message);
    empty when the error is about something else, such as two hubs that must differ."""

    def __init__(self, message: str, hubs: list[str] | tuple[str, ...] = ()):
        super().__init__(message)
        self.hubs = list(hubs)


class UnknownMeasure(KeyError):
    pass


class LookupQuery(BaseModel):
    kind: Literal["lookup"] = "lookup"
    hub: str
    measures: list[str]
    window: str
    year: int | None


class WindowOption(BaseModel):
    window: str
    year: int | None
    description: str


class FigureLookup(BaseModel):
    """One hub's figures for one window (US3), with the window in words and the other windows."""

    query: LookupQuery
    hub_id: str
    hub_name: str
    location: Location
    window: str
    figures: list[Figure]
    alternatives: list[WindowOption]  # the other windows that can be asked for (FR-005)
    snapshot_id: str
    data_as_of: str
    config_version: str


def available_measures(cfg: Config) -> list[str]:
    return [m.id for m in cfg.measures if m.kind in AVAILABLE_KINDS]


def lookup(
    cfg: Config,
    snapshot: Snapshot,
    hub_id: str,
    measure_ids: list[str] | tuple[str, ...] = (),
    window: str = "history",
    year: int | None = None,
) -> FigureLookup:
    """Figures for one hub over one window; with no measures, every available measure."""
    hub_ids = [h.id for h in cfg.hubs]
    if hub_id not in hub_ids:
        raise UnknownHub(f"unknown hub {hub_id!r}; valid: {', '.join(hub_ids)}", [hub_id])
    valid = available_measures(cfg)
    measure_ids = list(dict.fromkeys(measure_ids)) or valid
    unknown = [m for m in measure_ids if m not in valid]
    if unknown:
        raise UnknownMeasure(f"unknown or not yet available measures {unknown}; valid: {', '.join(valid)}")
    if year is not None and window not in ("calendar_year", "snow_season"):
        raise WindowError("year applies only to the calendar_year and snow_season windows")
    if year is None and window == "calendar_year":  # state the year used, so "last year" is explicit
        year = cfg.settings.windows.last_calendar_year
    elif year is None and window == "snow_season":
        year = cfg.settings.windows.last_winter_start_year
    hub = cfg.hub(hub_id)
    figs = [figure(cfg, snapshot, hub_id, m, window, year) for m in measure_ids]
    first = cfg.measure(measure_ids[0])
    return FigureLookup(
        query=LookupQuery(hub=hub_id, measures=measure_ids, window=window, year=year),
        hub_id=hub_id,
        hub_name=hub.name,
        location=location(hub),
        window=window,
        figures=figs,
        alternatives=[WindowOption(**o) for o in window_alternatives(cfg, first, window, year)],
        snapshot_id=snapshot.snapshot_id,
        data_as_of=snapshot.data_as_of,
        config_version=cfg.version,
    )
