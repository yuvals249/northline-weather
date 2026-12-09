"""Side-by-side figures for two or more hubs on chosen hazards (FR-011, US4).

A comparison is not a ranking: it shows each hub's figure for each measure of the chosen
hazards over one window, with its source and coverage, and names the hub with the highest
figure only among hubs that have a usable figure. A hazard that does not apply to a hub is shown
as "not_applicable" (D19), never 0; a hub without enough data shows "insufficient_data" and is
still compared on the measures it has (D18 applies to rankings, not to comparisons). No damage
field is read or returned (D15).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from northline.config import Config
from northline.engine.measures import Figure, Location, UnknownHub, figure, location
from northline.engine.ranking import UnknownHazard
from northline.engine.seasons import WindowError, periods_for
from northline.snapshot import Snapshot


class CompareQuery(BaseModel):
    kind: Literal["compare"] = "compare"
    hubs: list[str]
    hazards: list[str]
    measures: list[str]
    window: str
    year: int | None


class CompareHub(BaseModel):
    hub_id: str
    hub_name: str
    location: Location


class CompareLine(BaseModel):
    measure_id: str
    hazard: str
    label: str
    unit: str
    source: str
    figures: list[Figure]  # one per hub, in the order of `hubs`
    highest: list[str]  # hubs with the highest usable figure; empty when fewer than two are usable


class Comparison(BaseModel):
    query: CompareQuery
    hubs: list[CompareHub]
    measures: list[CompareLine]
    method: str
    snapshot_id: str
    data_as_of: str
    config_version: str


METHOD = (
    "Each figure is the hub's own count for the window, from its source; nothing is scaled or "
    "weighted. 'Highest' compares only hubs whose figure has sufficient data. A hazard configured "
    "as not applicable to a hub is shown as not applicable, never as 0."
)


def _usable(f: Figure) -> bool:
    return f.value is not None and f.status in ("ok", "no_events_recorded")


def compare(
    cfg: Config,
    snapshot: Snapshot,
    hub_ids: list[str] | tuple[str, ...],
    hazards: list[str] | tuple[str, ...] = (),
    window: str = "history",
    year: int | None = None,
) -> Comparison:
    valid_hubs = [h.id for h in cfg.hubs]
    hub_ids = list(dict.fromkeys(hub_ids))
    unknown = [h for h in hub_ids if h not in valid_hubs]
    if unknown:
        raise UnknownHub(f"unknown hubs {unknown}; valid: {', '.join(valid_hubs)}", unknown)
    if len(hub_ids) < 2:
        raise UnknownHub("name at least two different hubs to compare")
    hazards = list(dict.fromkeys(hazards)) or list(cfg.hazards)
    bad = [h for h in hazards if h not in cfg.hazards]
    if bad:
        raise UnknownHazard(f"unknown hazards {bad}; valid: {', '.join(cfg.hazards)}")
    if year is not None and window not in ("calendar_year", "snow_season"):
        raise WindowError("year applies only to the calendar_year and snow_season windows")
    if year is None and window == "calendar_year":  # state the year used (as lookups do, D24)
        year = cfg.settings.windows.last_calendar_year
    elif year is None and window == "snow_season":
        year = cfg.settings.windows.last_winter_start_year

    measures = [m for m in cfg.measures if m.hazard in hazards and not m.report_only]
    lines: list[CompareLine] = []
    for m in measures:
        periods_for(cfg, m, window, year)  # raises WindowError for a bad window or year
        figs = [figure(cfg, snapshot, h, m.id, window, year) for h in hub_ids]
        usable = [f for f in figs if _usable(f)]
        highest: list[str] = []
        if len(usable) >= 2:
            top = max(f.value for f in usable)  # type: ignore[type-var]
            highest = [f.hub_id for f in usable if f.value == top]
        lines.append(
            CompareLine(
                measure_id=m.id,
                hazard=m.hazard,
                label=m.label,
                unit=m.unit,
                source=m.source,
                figures=figs,
                highest=highest,
            )
        )
    return Comparison(
        query=CompareQuery(hubs=hub_ids, hazards=hazards, measures=[m.id for m in measures], window=window, year=year),
        hubs=[CompareHub(hub_id=h, hub_name=cfg.hub(h).name, location=location(cfg.hub(h))) for h in hub_ids],
        measures=lines,
        method=METHOD,
        snapshot_id=snapshot.snapshot_id,
        data_as_of=snapshot.data_as_of,
        config_version=cfg.version,
    )
