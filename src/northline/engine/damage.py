"""Reported damage from NOAA Storm Events, separate from every count and score (FR-011, FR-011a).

The only module that reads the damage columns. For one hub, measure and window it returns a
`DamageReport` describing the same events or storms as the count (D11):

- ice storms, floods and severe storms: every record of the measure's event types for the hub
  in the window (the records behind the event-day count);
- hurricanes (D12): the configured hurricane and tropical storm records that begin from
  `match_days_before` before to `match_days_after` after the date of a HURDAT2 hit for the hub;
  a record in two windows goes to the nearer hit date (ties to the earlier storm) and is flagged;
- snow, cold and heat (D13): the configured NWS records whose dates overlap a day counted for
  that measure at the hub's station; if the station's days are unknown (the measure is
  insufficient data, or the record's season fails the completeness rule, or the overlapping
  days have no value) the record is not included with reason `station_days_unknown`.

A blank amount is "not reported" (null), never $0, and is left out of the total; a reported 0 is
$0. Each block lists the event IDs behind its amounts and how many records were not included,
with reasons. Damage never enters a ranking, explanation, comparison or figure (D15).
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel

from northline.config import Config, Hub, Measure
from northline.engine.measures import (
    _OPS,
    Location,
    Period,
    UnknownHub,
    UnknownMeasure,
    _common,
    _hub_hits,
    _loaded_years,
    OfficeGaps,
    figure,
    hub_series,
    location,
    office_gap_note,
    office_gaps,
)
from northline.engine.seasons import Season, WindowError, periods_for
from northline.snapshot import Snapshot

DamageStatus = Literal["ok", "no_matching_records", "not_applicable", "insufficient_data"]
NotIncludedReason = Literal["outside_window", "no_counted_day", "station_days_unknown"]


class DamageTotal(BaseModel):
    reported_total_usd: float | None  # null = "not reported" (no matched event has an amount)
    events_reported: int
    events_not_reported: int


class DamageEvent(BaseModel):
    event_id: int
    date: str  # begin date
    end_date: str
    event_type: str
    area: str  # county or zone name, as written in Storm Events
    property_usd: float | None  # null = "not reported"
    crops_usd: float | None
    source_file: str
    storm_id: str | None = None  # hurricanes: the matched HURDAT2 hit
    storm_name: str | None = None
    hit_date: str | None = None
    matched_day: str | None = None  # snow, cold, heat: the counted station day it overlaps
    flags: list[str] = []


class NotIncluded(BaseModel):
    count: int
    reasons: dict[str, int]  # outside_window | no_counted_day | station_days_unknown
    event_ids: list[int]


class StormDamage(BaseModel):
    storm_id: str
    name: str
    hit_date: str
    events_matched: int
    property_usd: float | None
    hit_month_without_office_records: bool = False  # D31: the hit's month has no records from the office


class DamageReport(BaseModel):
    hub_id: str
    hub_name: str
    measure_id: str
    measure_label: str
    period: Period
    label: str  # the configured label, always present
    note: str | None
    status: DamageStatus
    events_matched: int
    property: DamageTotal
    crops: DamageTotal
    events: list[DamageEvent]
    storms: list[StormDamage] | None  # hurricanes: every hit in the window, with or without records
    records_not_included: NotIncluded
    office_gaps: OfficeGaps | None  # months of the window with no records from the hub's NWS office (D31)
    coverage_note: str | None
    location: Location
    source: dict
    snapshot_id: str
    data_as_of: str
    config_version: str


class DamageQuery(BaseModel):
    kind: Literal["damage"] = "damage"
    hubs: list[str]
    measures: list[str]
    window: str
    year: int | None


class DamageResult(BaseModel):
    query: DamageQuery
    label: str
    reports: list[DamageReport]
    snapshot_id: str
    data_as_of: str
    config_version: str


@lru_cache(maxsize=256)
def _records(snapshot: Snapshot, hub_id: str, event_types: tuple[str, ...]) -> tuple[tuple, ...]:
    marks = ",".join("?" for _ in event_types)
    return tuple(
        snapshot.conn.execute(
            "SELECT event_id, event_type, begin_date, end_date, cz_name, damage_property_usd, damage_crops_usd,"
            f" source_file FROM events WHERE hub_id = ? AND event_type IN ({marks}) ORDER BY begin_date, event_id",
            (hub_id, *event_types),
        ).fetchall()
    )


def _event(row: tuple, **extra) -> DamageEvent:
    eid, etype, begin, end, area, prop, crops, src = row
    return DamageEvent(
        event_id=int(eid), date=begin, end_date=end, event_type=etype, area=area, property_usd=prop,
        crops_usd=crops, source_file=src, **extra,
    )


def _total(events: list[DamageEvent], field: str) -> DamageTotal:
    amounts = [getattr(e, field) for e in events]
    reported = [a for a in amounts if a is not None]
    return DamageTotal(
        reported_total_usd=round(sum(reported), 2) if reported else None,
        events_reported=len(reported),
        events_not_reported=len(amounts) - len(reported),
    )


def _in_window(periods: list[Season], d: date) -> Season | None:
    return next((s for s in periods if s.contains(d)), None)


def _direct(cfg, snapshot, hub, measure, periods):
    """Ice storms, floods, severe storms: the records behind the count (loaded years only)."""
    loaded = _loaded_years(snapshot)
    events = []
    for row in _records(snapshot, hub.id, tuple(measure.event_types)):
        s = _in_window(periods, date.fromisoformat(row[2]))
        if s is not None and all(y in loaded for y in s.years):
            events.append(_event(row))
    return events, [], None


def _hurricane(cfg, snapshot, hub, measure, periods, gap_months=frozenset()):
    rule = cfg.settings.damage.hurricanes
    hits = _hub_hits(snapshot, hub.id)
    events: list[DamageEvent] = []
    excluded: list[tuple[int, str]] = []
    for row in _records(snapshot, hub.id, tuple(rule.event_types)):
        begin = date.fromisoformat(row[2])
        if _in_window(periods, begin) is None:
            continue
        near = [
            (abs((begin - d).days), d, sid, name)
            for sid, name, d in hits
            if d - timedelta(rule.match_days_before) <= begin <= d + timedelta(rule.match_days_after)
        ]
        if not near:
            excluded.append((int(row[0]), "outside_window"))
            continue
        near.sort(key=lambda n: (n[0], n[1], n[2]))  # nearer hit date, then the earlier storm
        _, d, sid, name = near[0]
        flags = ["matched_two_hits"] if len(near) > 1 else []
        events.append(_event(row, storm_id=sid, storm_name=name, hit_date=d.isoformat(), flags=flags))
    storms = []
    for sid, name, d in hits:
        if _in_window(periods, d) is None:
            continue
        mine = [e for e in events if e.storm_id == sid]
        storms.append(
            StormDamage(storm_id=sid, name=name, hit_date=d.isoformat(), events_matched=len(mine),
                        property_usd=_total(mine, "property_usd").reported_total_usd,
                        hit_month_without_office_records=f"{d.year}-{d.month:02d}" in gap_months)
        )
    return events, excluded, storms


def _station_days(cfg, snapshot, hub, measure, periods, fig):
    """Snow, cold, heat: records whose dates overlap a counted day at the hub's station (D13)."""
    types = tuple(cfg.settings.damage.station_days.get(measure.id, ()))
    series, _ = hub_series(snapshot, hub, measure.element)
    test = _OPS[measure.op]
    counted_seasons = {sv.season for sv in fig.seasons if sv.counted}
    events: list[DamageEvent] = []
    excluded: list[tuple[int, str]] = []
    for row in _records(snapshot, hub.id, types) if types else ():
        begin, end = date.fromisoformat(row[2]), date.fromisoformat(row[3])
        season = _in_window(periods, begin)
        if season is None:
            continue
        if fig.status == "insufficient_data" or season.label not in counted_seasons:
            excluded.append((int(row[0]), "station_days_unknown"))
            continue
        days = [begin + timedelta(n) for n in range((end - begin).days + 1)]
        days = [d for d in days if _in_window(periods, d) is not None]
        hit = next((d for d in days if series.get(d) is not None and test(series[d], measure.threshold)), None)
        if hit is not None:
            events.append(_event(row, matched_day=hit.isoformat()))
        elif any(series.get(d) is None for d in days):
            excluded.append((int(row[0]), "station_days_unknown"))
        else:
            excluded.append((int(row[0]), "no_counted_day"))
    return events, excluded, None


def _coverage_note(gaps: OfficeGaps, storms: list[StormDamage] | None) -> str | None:
    note = office_gap_note(gaps)
    if note is None:
        return None
    hit = [s for s in storms or [] if s.hit_month_without_office_records]
    if hit:
        names = ", ".join(f"{s.name} ({s.hit_date})" for s in hit)
        note += (
            f" The hit month of {names} is one of them: its damage may be missing from Storm Events,"
            " so no matching records there does not mean no damage."
        )
    return note


def damage_report(
    cfg: Config, snapshot: Snapshot, hub: Hub, measure: Measure, window: str = "history", year: int | None = None
) -> DamageReport:
    periods = periods_for(cfg, measure, window, year)
    fig = figure(cfg, snapshot, hub.id, measure.id, window, year)
    dmg = cfg.settings.damage
    source: dict = {
        "dataset": "NOAA Storm Events",
        "area": f"{hub.county_name} (FIPS {hub.county_fips}) and its NWS forecast zones",
        "event_types": list(measure.event_types),
    }
    storms = None
    loaded = _loaded_years(snapshot)
    gaps = office_gaps(snapshot, hub, [s for s in periods if all(y in loaded for y in s.years)])
    if measure.hazard in hub.hazards_not_applicable:
        status: DamageStatus = "not_applicable"
        events, excluded = [], []
    else:
        if measure.kind == "events":
            events, excluded, storms = _direct(cfg, snapshot, hub, measure, periods)
        elif measure.kind == "hurricane":
            events, excluded, storms = _hurricane(cfg, snapshot, hub, measure, periods, frozenset(gaps.months))
            source["event_types"] = list(dmg.hurricanes.event_types)
            source["matched_to"] = (
                f"NHC HURDAT2 hits for this hub; records beginning {dmg.hurricanes.match_days_before} day(s) "
                f"before to {dmg.hurricanes.match_days_after} day(s) after a hit date (D12)"
            )
        else:
            events, excluded, storms = _station_days(cfg, snapshot, hub, measure, periods, fig)
            source["event_types"] = list(dmg.station_days.get(measure.id, ()))
            bk = hub.backup_station
            backup = (
                f", with days it left blank filled from {bk.station_id} {bk.station_name} (D29)"
                if bk and measure.element in bk.elements
                else ""
            )
            source["matched_to"] = (
                f"days counted at station {hub.station_id} {hub.station_name} ({hub.station_county_name}){backup} (D13)"
            )
        if fig.status == "insufficient_data":
            status, events = "insufficient_data", []
        elif not events:
            status = "no_matching_records"
        else:
            status = "ok"
    source["source_files"] = sorted({e.source_file for e in events})
    period = _common(cfg, snapshot, hub, measure, periods)["period"]
    # amounts are totals over the window, not averages: drop the figure's "averaged per ..." wording
    base = period.description.removesuffix(", averaged per winter").removesuffix(", averaged per year")
    period = period.model_copy(update={"description": f"{base}, totals"})
    reasons = Counter(r for _, r in excluded)
    return DamageReport(
        hub_id=hub.id,
        hub_name=hub.name,
        measure_id=measure.id,
        measure_label=measure.label,
        period=period,
        label=dmg.label,
        note=dmg.notes.get(measure.id),
        status=status,
        events_matched=len(events),
        property=_total(events, "property_usd"),
        crops=_total(events, "crops_usd"),
        events=events,
        storms=storms,
        office_gaps=None if status == "not_applicable" else gaps,
        coverage_note=None if status == "not_applicable" else _coverage_note(gaps, storms),
        records_not_included=NotIncluded(
            count=len(excluded), reasons=dict(sorted(reasons.items())), event_ids=sorted(e for e, _ in excluded)
        ),
        location=location(hub),
        source=source,
        snapshot_id=snapshot.snapshot_id,
        data_as_of=snapshot.data_as_of,
        config_version=cfg.version,
    )


def damage(
    cfg: Config,
    snapshot: Snapshot,
    hub_ids: list[str] | tuple[str, ...],
    measure_ids: list[str] | tuple[str, ...] = (),
    window: str = "history",
    year: int | None = None,
) -> DamageResult:
    """Damage blocks for each hub and measure (the measures in `[damage].measures`)."""
    valid_hubs = [h.id for h in cfg.hubs]
    hub_ids = list(dict.fromkeys(hub_ids))
    if not hub_ids or any(h not in valid_hubs for h in hub_ids):
        unknown = [h for h in hub_ids if h not in valid_hubs]
        raise UnknownHub(f"unknown or missing hubs {hub_ids}; valid: {', '.join(valid_hubs)}", unknown)
    allowed = list(cfg.settings.damage.measures)
    measure_ids = list(dict.fromkeys(measure_ids)) or allowed
    bad = [m for m in measure_ids if m not in allowed]
    if bad:
        raise UnknownMeasure(f"no damage for measures {bad}; valid: {', '.join(allowed)}")
    if year is not None and window not in ("calendar_year", "snow_season"):
        raise WindowError("year applies only to the calendar_year and snow_season windows")
    if year is None and window == "calendar_year":
        year = cfg.settings.windows.last_calendar_year
    elif year is None and window == "snow_season":
        year = cfg.settings.windows.last_winter_start_year
    reports = [
        damage_report(cfg, snapshot, cfg.hub(h), cfg.measure(m), window, year) for h in hub_ids for m in measure_ids
    ]
    return DamageResult(
        query=DamageQuery(hubs=hub_ids, measures=measure_ids, window=window, year=year),
        label=cfg.settings.damage.label,
        reports=reports,
        snapshot_id=snapshot.snapshot_id,
        data_as_of=snapshot.data_as_of,
        config_version=cfg.version,
    )
