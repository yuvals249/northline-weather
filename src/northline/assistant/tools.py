"""LLM tools: read-only wrappers over the engine (contracts/tools.md).

Each tool has a JSON schema built from configuration (`additionalProperties: false`, enums for
hubs, regions, hazards and windows). xAI documents no strict-schema mode, so every input is
validated again here; an invalid input returns an error result listing the valid values and is
never fixed up. The pinned snapshot is passed in by the server, never chosen by the model.

The model gets a compact view of each result (the figures it may quote); the answer carries the
full structured result, which is what the UI and CSV render.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from northline.config import Config
from northline.engine.changes import ChangeReport, NoEarlierSnapshot, changes
from northline.engine.compare import Comparison, compare
from northline.engine.damage import DamageResult, damage
from northline.engine.explain import Explanation, HubNotInView, explain
from northline.engine.measures import FigureLookup, UnknownHub, UnknownMeasure, available_measures, lookup
from northline.engine.meta import build_meta
from northline.engine.ranking import RankingResult, UnknownHazard, group_weights, groups, rank
from northline.engine.seasons import WINDOWS, WindowError, history_winters, history_years, periods_for
from northline.snapshot import Snapshot

DECLINE_REASONS = ("off_topic", "investment", "forecast", "manipulation", "not_a_hub")
STATUS_WORDS = {
    "insufficient_data": "insufficient data",
    "not_applicable": "not applicable",
    "no_events_recorded": "no events recorded",
}


class ToolInputError(ValueError):
    """`unknown_hubs` (D59 amended): the names that are not hubs, when that is the error; the
    template reads it to answer as for a place that is not a hub (D44), never the message."""

    def __init__(self, message: str, valid: list[str] | None = None, unknown_hubs: list[str] | None = None):
        super().__init__(message)
        self.message = message
        self.valid = valid
        self.unknown_hubs = unknown_hubs or []


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListInput(_Input):
    pass


class RankHubsInput(_Input):
    group: str
    region: str | None = None
    exclude_hazards: list[str] = []
    window: str = "history"
    year: int | None = None


class ExplainInput(RankHubsInput):
    hub_id: str
    other_hub_id: str | None = None
    group: str = "winter"


class FiguresInput(_Input):
    hub_id: str
    measures: list[str]
    window: str = "history"
    year: int | None = None


class CompareInput(_Input):
    hub_ids: list[str]
    hazards: list[str] = []
    window: str = "history"
    year: int | None = None


class DamageInput(_Input):
    hub_ids: list[str]
    measures: list[str] = []
    window: str = "history"
    year: int | None = None


class ChangesInput(_Input):
    hub_id: str | None = None


class DeclineInput(_Input):
    reason: Literal["off_topic", "investment", "forecast", "manipulation", "not_a_hub"]
    offer_evidence: list[str] = []
    places: list[str] = []  # not_a_hub: the places named that are not hubs (D44)
    hazards: list[str] = []  # forecast: the hazards asked about, for the evidence (D36)


@dataclass
class ToolResult:
    name: str
    ok: bool
    output: dict[str, Any]  # what the model sees
    kind: str = "error"  # ranking | explanation | figures | comparison | damage | changes | meta | info | decline | error
    result: dict[str, Any] | None = None  # full structured result for the answer
    query: dict[str, Any] | None = None  # the validated input, for results
    refusal_reason: str | None = None
    validation: str = "ok"
    summary: str = ""
    evidence_hubs: list[str] = field(default_factory=list)
    evidence_hazards: list[str] = field(default_factory=list)
    places: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # D61: shown with the answer as notices


# ------------------------------------------------------------------- user-named values (D61)


def member_event_types(cfg: Config) -> dict[str, list[str]]:
    """Per hazard, the NOAA Storm Events types its event measures count (config `event_types`).
    Only these make an event type a member of a hazard; damage matching lists are not membership."""
    out: dict[str, list[str]] = {}
    for m in cfg.measures:
        if m.kind == "events" and m.event_types:
            out.setdefault(m.hazard, []).extend(t for t in m.event_types if t not in out.get(m.hazard, []))
    return out


def _key(name: str) -> str:
    return " ".join(name.strip().casefold().replace("_", " ").split())


def same_value(name: str, choices: list[tuple[str, str]]) -> str | None:
    """D61: the ID whose ID or display name is `name`, ignoring case, spaces and underscores
    ("Chicago", "kansas city", "Severe Storms"); None if there is none. The same value written
    differently, never a different value."""
    key = _key(name)
    return next((cid for cid, label in choices if key in (_key(cid), _key(label))), None)


def _hub_ids(cfg: Config, names: list[str]) -> list[str]:
    choices = [(h.id, h.name) for h in cfg.hubs]
    return [same_value(n, choices) or n for n in names]  # an unknown name stays, so the engine rejects it


def _forms(name: str) -> set[str]:
    n = name.strip().casefold().replace("_", " ")
    return {n, n[:-2] if n.endswith("es") else n, n[:-1] if n.endswith("s") else n}


def resolve_hazard(cfg: Config, name: str, valid: list[str]) -> tuple[str, str | None]:
    """D61: a hazard the user named is either one of `valid` as given, or a Storm Events type that
    the data counts in exactly one hazard (then that hazard, with a note saying so). Anything else
    is rejected with the valid values; it is never replaced by a different valid value."""
    if name in valid:
        return name, None
    same = same_value(name, [(v, v) for v in valid])
    if same:
        return same, None
    owners = {h for h, types in member_event_types(cfg).items() for t in types if _forms(name) & _forms(t)}
    owners &= set(valid)
    if len(owners) == 1:
        hazard = owners.pop()
        types = member_event_types(cfg)[hazard]
        named = next(t for t in types if _forms(name) & _forms(t))
        others = [t for t in types if t != named]
        note = (
            f"{named} has no measure of its own: it is counted in {hazard.replace('_', ' ')}"
            + (f", together with {', '.join(others[:-1]) + ' and ' if len(others) > 1 else ''}{others[-1]}" if others else "")
            + " (days with any of these NOAA Storm Events records)."
        )
        return hazard, note
    raise ToolInputError(f"unknown hazard {name!r}", list(valid))


def hazard_values(cfg: Config, valid: list[str]) -> list[str]:
    """The valid hazard values and, for each, the Storm Events types counted in it."""
    members = member_event_types(cfg)
    return [f"{v} ({', '.join(members[v])})" if v in members else v for v in valid]


def _hub_list(cfg: Config) -> str:
    return ", ".join(f"{h.id} ({h.name})" for h in cfg.hubs)


# ------------------------------------------------------------------------------ schemas


def tool_schemas(cfg: Config) -> list[dict[str, Any]]:
    """Function tools in the Responses API format."""
    # D61: no enum on a value the user names (hub, region, hazard): the model passes the name as
    # given, and the server maps it to the data or rejects it with the valid values. An enum made
    # the model swap an unknown name ("the South") for the one valid value (Midwest).
    hub = {"type": "string", "description": f"a hub ID: {_hub_list(cfg)}"}
    hub_array = {"type": "array", "items": {"type": "string"}, "description": f"hub IDs: {_hub_list(cfg)}"}
    hazard_array = {
        "type": "array",
        "items": {"type": "string"},
        "description": "hazards: " + "; ".join(hazard_values(cfg, list(cfg.hazards))),
    }
    ranking_params = _ranking_properties(cfg)
    return [
        {
            "type": "function",
            "name": "list_hubs_and_regions",
            "description": "List the configured hubs (with station and counties), regions, hazards, measures "
            "with thresholds and sources, time windows and the data snapshot.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "type": "function",
            "name": "rank_hubs",
            "description": "Rank hubs by weather risk with the fixed, deterministic method. Returns ranked hubs "
            "with scores and figures, hubs not ranked for lack of data with the reason, the parameters used, "
            "sources and the snapshot. Use group 'winter' for winter weather questions, 'all' for all hazards "
            "(snow, cold, ice, heat, hurricanes, floods, severe storms; equal weights), or one hazard to rank "
            "on that hazard alone.",
            "parameters": {
                "type": "object",
                "properties": ranking_params,
                "required": ["group"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "get_hub_figures",
            "description": "Get one hub's figures for one time window: the value, threshold, exact dates, station or "
            "area, coverage (days with data and days missing) and source, plus the other windows that can be "
            "asked for. 'Last year' means calendar_year (the last complete calendar year); 'last winter' means "
            "last_winter (November to March).",
            "parameters": {
                "type": "object",
                "properties": {
                    "hub_id": hub,
                    "measures": {
                        "type": "array",
                        "items": {"type": "string", "enum": available_measures(cfg)},
                        "description": "measure IDs, for example ['snow_days']",
                    },
                    "window": ranking_params["window"],
                    "year": ranking_params["year"],
                },
                "required": ["hub_id", "measures"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "compare_hubs",
            "description": "Compare two or more hubs side by side on chosen hazards for one time window: each "
            "hub's figure per measure with its source and coverage, 'not applicable' where a hazard does not "
            "apply, and which hub is highest. Not a ranking: nothing is scaled or weighted. Omit hazards for "
            "all of them.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hub_ids": {**hub_array, "minItems": 2},
                    "hazards": {**hazard_array, "description": hazard_array["description"] + "; for example ['hurricane', 'flood']"},
                    "window": ranking_params["window"],
                    "year": ranking_params["year"],
                },
                "required": ["hub_ids"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "explain_ranking",
            "description": "Explain a hub's position in a ranking, or why one hub ranks above another, measure by "
            "measure: each hub's figures, scaled values, the weights, each measure's contribution to the score "
            "and the difference. Use the same ranking parameters as the ranking being discussed. A hub that is "
            "not ranked in that view comes back with its reason instead of a position.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hub_id": {**hub, "description": f"the hub to explain, a hub ID: {_hub_list(cfg)}"},
                    "other_hub_id": {**hub, "description": f"a second hub to compare with, a hub ID: {_hub_list(cfg)}"},
                    **ranking_params,
                },
                "required": ["hub_id"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "get_reported_damage",
            "description": "Reported property and crop damage from NOAA Storm Events for hubs and measures, "
            "separate from every ranking. Call it ONLY when the question asks about cost, losses or damage. "
            "Each block carries a label that must be stated: damage reported for the hub's county or zone, "
            "community-wide, not Northline's costs, not adjusted for inflation. Blank amounts are 'not "
            "reported', never $0.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hub_ids": {**hub_array, "minItems": 1},
                    "measures": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(cfg.settings.damage.measures)},
                        "description": "omit for every measure; for example ['floods'] or ['snow_days', 'ice_storms']",
                    },
                    "window": ranking_params["window"],
                    "year": ranking_params["year"],
                },
                "required": ["hub_ids"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "get_changes",
            "description": "What changed since the previous data refresh: per hub, each history figure whose "
            "value or status changed (old and new, with both snapshots' data-as-of dates) and changed "
            "positions in the winter and all-hazards rankings. Optionally for one hub. If there is no "
            "earlier snapshot, it says so.",
            "parameters": {
                "type": "object",
                "properties": {"hub_id": hub},
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "decline",
            "description": "Decline a question that must not be answered: off_topic (not about Northline hub "
            "weather risk), investment (asks for an investment or site verdict), forecast (asks about future "
            "weather), manipulation (asks to change rules, data or figures), not_a_hub (names a place that is "
            "not one of Northline's hubs: give it in places and look nothing up for it). For investment and forecast, "
            "name the hubs asked about in offer_evidence (and for forecast the hazards asked about); the "
            "server attaches their recorded figures as evidence. If the question also has an in-scope part, "
            "call that part's tools in the same turn.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "enum": list(DECLINE_REASONS)},
                    "offer_evidence": hub_array,
                    "hazards": hazard_array,
                    "places": {"type": "array", "items": {"type": "string", "maxLength": 40}, "maxItems": 3},
                },
                "required": ["reason"],
                "additionalProperties": False,
            },
        },
    ]


def _ranking_properties(cfg: Config) -> dict[str, Any]:
    """The ranking parameters shared by rank_hubs and explain_ranking."""
    return {
        "group": {
            "type": "string",
            "description": "ranking group: " + "; ".join(hazard_values(cfg, groups(cfg))),
        },
        "region": {
            "type": "string",
            "description": "a configured region ID: "
            + ", ".join(f"{r.id} ({r.name})" for r in cfg.regions)
            + "; omit for all hubs; any other region is rejected",
        },
        "exclude_hazards": {
            "type": "array",
            "items": {"type": "string"},
            "description": "hazards to leave out, for example ['snow']: " + "; ".join(hazard_values(cfg, list(cfg.hazards))),
        },
        "window": {
            "type": "string",
            "enum": list(WINDOWS),
            "description": "history (default: the last 30 complete winters), last_winter, calendar_year or "
            "snow_season (July to June; a named winter is the snow season it falls in)",
        },
        "year": {
            "type": "integer",
            "description": "only for calendar_year (the year) or snow_season (its start year). Pass the time "
            "the question names even when it is not in the data (this year, this winter, next winter, "
            "2027): the server answers a period that is not complete from the history window and says so",
        },
    }


# --------------------------------------------------------------------------- validation


def _parse(model: type[_Input], arguments: dict[str, Any] | str, cfg: Config | None = None) -> _Input:
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError as exc:
            raise ToolInputError("the tool input is not valid JSON") from exc
    if not isinstance(arguments, dict):
        raise ToolInputError("the tool input must be a JSON object")
    try:
        inp = model.model_validate(arguments)
    except ValidationError as exc:
        fields = sorted(model.model_fields)
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors())
        raise ToolInputError(f"invalid input ({problems})", fields or None) from exc
    if cfg is not None:  # D61: a hub written as its name or in other case is the same hub
        for attr in ("hub_id", "other_hub_id"):
            if getattr(inp, attr, None):
                setattr(inp, attr, _hub_ids(cfg, [getattr(inp, attr)])[0])
        for attr in ("hub_ids", "offer_evidence"):
            if getattr(inp, attr, None):
                setattr(inp, attr, _hub_ids(cfg, getattr(inp, attr)))
    return inp


def reporting_notes(result: Any) -> list[str]:
    """D65: one notice per known reporting change on any figure in a result, in order, once."""
    out: list[str] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            rc = x.get("reporting_change")
            if isinstance(rc, dict) and rc.get("note"):
                text = f"Reporting change: {rc['note']}"
                if text not in out:
                    out.append(text)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(result)
    return out


def _with_notes(view: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    """D61: the notes go to the model too, marked as already shown, so it does not repeat them."""
    if notes:
        view = {**view, "notes_shown_to_user": notes}
    return view


def _check_window(cfg: Config, inp: RankHubsInput | FiguresInput | CompareInput | DamageInput) -> list[str]:
    """D63: one rule against the data's coverage, never the question's wording. A calendar year or
    snow season that ends after the last complete one in the data (this year, this winter, right
    now, next winter, 2027) is answered from the history window, with one note saying so; the
    query records the window used. A year before the data stays an error with the valid range."""
    if inp.window not in WINDOWS:
        raise ToolInputError(f"unknown window {inp.window!r}", list(WINDOWS))
    if inp.year is not None and inp.window not in ("calendar_year", "snow_season"):
        raise ToolInputError("year applies only to the calendar_year and snow_season windows", list(WINDOWS))
    w = cfg.settings.windows
    last = w.last_calendar_year if inp.window == "calendar_year" else w.last_winter_start_year
    if inp.year is None or inp.year <= last:
        return []
    asked = f"{inp.year}" if inp.window == "calendar_year" else f"the {inp.year}-{(inp.year + 1) % 100:02d} winter"
    winters, years = history_winters(cfg), history_years(cfg)
    inp.window, inp.year = "history", None
    return [
        f"{asked[0].upper()}{asked[1:]} is not complete in the stored data, so this answer uses the history "
        f"window: the last {len(winters)} complete winters ({winters[0].label} to {winters[-1].label}) and "
        f"calendar years ({years[0].label} to {years[-1].label}). This is history, not a forecast."
    ]


def _resolve_hazards(cfg: Config, names: list[str], notes: list[str]) -> list[str]:
    out = []
    for name in names:
        hazard, note = resolve_hazard(cfg, name, list(cfg.hazards))
        out.append(hazard)
        if note and note not in notes:
            notes.append(note)
    return out


def _check_rank(cfg: Config, inp: RankHubsInput) -> list[str]:
    """Validate the ranking parameters; a named Storm Events type becomes its hazard (D61).
    Returns the notes that say so."""
    notes: list[str] = []
    try:
        inp.group, note = resolve_hazard(cfg, inp.group, groups(cfg))
    except ToolInputError as exc:
        raise ToolInputError(f"unknown ranking group {inp.group!r}", exc.valid) from exc
    if note:
        notes.append(note)
    regions = [r.id for r in cfg.regions]
    if inp.region is not None:
        inp.region = same_value(inp.region, [(r.id, r.name) for r in cfg.regions]) or inp.region
    if inp.region is not None and inp.region not in regions:
        raise ToolInputError(f"unknown region {inp.region!r}", regions)
    inp.exclude_hazards = _resolve_hazards(cfg, inp.exclude_hazards, notes)
    notes.extend(_check_window(cfg, inp))
    try:
        periods_for(cfg, cfg.measure(next(iter(group_weights(cfg, inp.group)))), inp.window, inp.year)
    except WindowError as exc:
        raise ToolInputError(str(exc)) from exc
    return notes


# --------------------------------------------------------------------------------- views


def _gaps_view(g) -> dict[str, Any] | None:
    """D31: months with no records at all from the hub's NWS office, for the model to mention."""
    if g is None or not g.months:
        return None
    return {
        "office": g.wfo,
        "months_without_records": len(g.months),
        "months_in_window": g.months_in_window,
        **({"months": g.months, "usual_records_that_month": g.usual_records} if len(g.months) <= 6 else {}),
        "meaning": "missing from the database or a quiet month; a 0 there is not confirmed; the usual count "
        "is context, not proof",
    }


OFFICE_GAPS_MEANING = (
    "office_gaps: months in the window with no Storm Events records at all from the hub's NWS office; "
    "missing from the database or a quiet month, so a 0 there is not confirmed"
)


def _gaps_meaning(figures) -> dict[str, str]:
    """D53: the meaning of office_gaps, once per result rather than once per figure."""
    return {"office_gaps_meaning": OFFICE_GAPS_MEANING} if any(
        f.coverage is not None and f.coverage.office_gaps and f.coverage.office_gaps.months for f in figures
    ) else {}


def _backup_view(b) -> str | None:
    if b is None:
        return None
    return (
        f"{b.days_filled} days the station left blank filled from {b.station_id} {b.station_name} "
        f"({b.station_county}, {b.distance_km:g} km away)"
    )


def _figure_view(f) -> dict[str, Any]:
    out: dict[str, Any] = {"value": STATUS_WORDS.get(f.status) if f.value is None else round(f.value, 2)}
    if f.status == "no_events_recorded":
        out["note"] = "no events recorded"
    if f.coverage is not None:
        out["seasons_used"] = f"{f.coverage.seasons_used} of {f.coverage.seasons_total}"
        g = f.coverage.office_gaps
        if g and g.months:
            # D53: the office and the months in the window, so a sentence can name both
            out["office_gaps"] = {"office": g.wfo, "months_without_records": len(g.months), "months_in_window": g.months_in_window}
    if f.source.backup_station:
        out["filled_from"] = _backup_view(f.source.backup_station)
    if f.source.reason:
        out["not_applicable_because"] = f.source.reason
    return out


def _location_view(loc) -> dict[str, Any]:
    out = {
        "station": f"{loc.station_id} {loc.station_name}",
        "station_county": loc.station_county,
        "event_county": loc.event_county,
    }
    if loc.note:
        out["note"] = loc.note
    return out


def ranking_view(r: RankingResult) -> dict[str, Any]:
    """The figures the model may quote, without per-season detail or record IDs."""
    p = r.parameters_used
    return {
        "ranking": p["ranking"],
        "region": p["region"],
        "time_windows": {
            k: {"label": v["label"], "seasons" if k == "winter" else "years": v["periods"]}
            for k, v in p["time_windows"].items()
        },
        "measures": [{"id": m["id"], "label": m["label"], "weight": m["weight"]} for m in p["measures"]],
        "excluded_hazards": p["excluded_hazards"],
        **(
            {"excluded_not_in_view": p["excluded_not_in_view"],
             "note": "these hazards are not part of this ranking, so excluding them changes nothing"}
            if p.get("excluded_not_in_view")
            else {}
        ),
        "ranked": [
            {
                "rank": row.rank,
                "hub_id": row.hub_id,
                "hub": row.hub_name,
                "score": row.score,
                "tied_with": row.tied_with,
                "figures": {f.measure_id: _figure_view(f) for f in row.figures},
                "flags": [fl for fl in row.flags if not fl.startswith("office_months_without_records:")],  # D53: in the figure
                "location": _location_view(row.location),
            }
            for row in r.rows
        ],
        "not_ranked": [
            {
                "hub_id": nr.hub_id,
                "hub": nr.hub_name,
                "reason": nr.reason,
                "figures": {f.measure_id: _figure_view(f) for f in nr.figures},
                "location": _location_view(nr.location),
            }
            for nr in r.not_ranked
        ],
        **_gaps_meaning([f for e in [*r.rows, *r.not_ranked] for f in e.figures]),
        "method": r.method,
        "completeness_rule": p["completeness_rule"],
        "snapshot_id": r.snapshot_id,
        "data_as_of": r.data_as_of,
        "config_version": r.config_version,
    }


def _lookup_figure_view(f) -> dict[str, Any]:
    d = f.definition
    out: dict[str, Any] = {
        "measure": f.measure_id,
        "label": d.label,
        "value": STATUS_WORDS.get(f.status) if f.value is None else round(f.value, 2),
        "unit": f.unit,
        "window": f.period.description,
    }
    if d.threshold is not None:
        out["threshold"] = f"{d.op} {d.threshold:g} {d.threshold_unit}"
    if f.status == "no_events_recorded":
        out["note"] = "no events recorded; a missing event report cannot be detected"
    c = f.coverage
    if c is not None:
        if c.valid_days is not None:
            out["coverage"] = {"days_with_data": c.valid_days, "days_in_window": c.expected_days, "days_missing": c.missing_days}
        else:
            out["coverage"] = {"years_loaded": c.years_loaded, "years_in_window": c.years_expected, "note": c.note}
            if gaps := _gaps_view(c.office_gaps):
                out["coverage"]["office_gaps"] = gaps
        if f.period.seasons > 1:
            out["coverage"]["seasons_used"] = f"{c.seasons_used} of {c.seasons_total}"
    if f.flags:
        out["flags"] = f.flags
    src = f.source
    out["source"] = src.dataset + (f", station {src.station_id} {src.station_name}" if src.station_id else "") + (
        f", {src.area}" if src.area else ""
    )
    if src.record_ids:
        out["event_records"] = len(src.record_ids)
    if src.storms:
        out["storms"] = [f"{st.name} ({st.hit_date})" for st in src.storms]
        out["storm_count"] = len(src.storms)  # so "from 2 storms" is a sourced number (D21)
    if src.rule:
        out["rule"] = src.rule
    if src.backup_station:
        out["filled_from"] = _backup_view(src.backup_station)
    if src.reason:
        out["not_applicable_because"] = src.reason
    return out


def lookup_view(lk: FigureLookup) -> dict[str, Any]:
    return {
        "hub_id": lk.hub_id,
        "hub": lk.hub_name,
        "location": _location_view(lk.location),
        "figures": [_lookup_figure_view(f) for f in lk.figures],
        "other_windows": [o.description for o in lk.alternatives],
        "snapshot_id": lk.snapshot_id,
        "data_as_of": lk.data_as_of,
        "config_version": lk.config_version,
    }


def comparison_view(c: Comparison) -> dict[str, Any]:
    names = {h.hub_id: h.hub_name for h in c.hubs}
    return {
        "hubs": [{"hub_id": h.hub_id, "hub": h.hub_name, "location": _location_view(h.location)} for h in c.hubs],
        "measures": [
            {
                "id": ln.measure_id,
                "hazard": ln.hazard,
                "label": ln.label,
                "unit": ln.unit,
                "figures": {f.hub_id: _lookup_figure_view(f) for f in ln.figures},
                "highest": [names[h] for h in ln.highest],
            }
            for ln in c.measures
        ],
        "method": c.method,
        "snapshot_id": c.snapshot_id,
        "data_as_of": c.data_as_of,
        "config_version": c.config_version,
    }


NOT_REPORTED = "not reported"
DAMAGE_STATUS_WORDS = {
    "ok": "ok",
    "no_matching_records": "no matching records",
    "not_applicable": "not applicable",
    "insufficient_data": "insufficient data (the station's days are unknown)",
}
LARGEST_EVENTS = 5


def _usd(value: float | None) -> float | str:
    return NOT_REPORTED if value is None else value


def _money(value: float | None) -> str:
    from northline.assistant.template import money

    return money(value)


def damage_view(d: DamageResult) -> dict[str, Any]:
    """What the model may quote: totals, counts and the largest events; the full list stays in
    the result. Amounts are under keys ending in _usd, the only source of dollar figures for the
    number guard (D28)."""
    reports = []
    for r in d.reports:
        out: dict[str, Any] = {
            "hub_id": r.hub_id,
            "hub": r.hub_name,
            "measure": r.measure_id,
            "measure_label": r.measure_label,
            "window": r.period.description,
            "status": DAMAGE_STATUS_WORDS[r.status],
            "events_matched": r.events_matched,
        }
        if r.note:
            out["note"] = r.note
        if r.status in ("ok",):
            for part in ("property", "crops"):
                t = getattr(r, part)
                out[part] = {
                    "reported_total": _money(t.reported_total_usd),  # write it like this
                    "reported_total_usd": _usd(t.reported_total_usd),
                    "events_reported": t.events_reported,
                    "events_not_reported": t.events_not_reported,
                }
            ranked = sorted(r.events, key=lambda e: (-(e.property_usd or 0) - (e.crops_usd or 0), e.date, e.event_id))
            out["largest_events"] = [
                {
                    "event_id": e.event_id,
                    "date": e.date,
                    "type": e.event_type,
                    "property": _money(e.property_usd),
                    "crops": _money(e.crops_usd),
                    "property_usd": _usd(e.property_usd),
                    "crops_usd": _usd(e.crops_usd),
                    **({"storm": f"{e.storm_name} ({e.storm_id})", "hit_date": e.hit_date} if e.storm_id else {}),
                    **({"matched_day": e.matched_day} if e.matched_day else {}),
                    **({"flags": e.flags} if e.flags else {}),
                }
                for e in ranked[:LARGEST_EVENTS]
            ]
            if len(r.events) > LARGEST_EVENTS:
                out["events_listed"] = f"the {LARGEST_EVENTS} largest of {len(r.events)}; all are in the result"
        if r.storms is not None:
            out["storms"] = [
                {"storm": f"{s.name} ({s.storm_id})", "hit_date": s.hit_date, "events_matched": s.events_matched,
                 "property": _money(s.property_usd), "property_usd": _usd(s.property_usd),
                 **({"hit_month_without_office_records": True} if s.hit_month_without_office_records else {})}
                for s in r.storms
            ]
            out["storm_count"] = len(r.storms)
        if r.coverage_note:
            out["coverage_note"] = r.coverage_note
        nr = r.records_not_included
        out["records_not_included"] = {"count": nr.count, **({"reasons": nr.reasons} if nr.reasons else {})}
        out["location"] = _location_view(r.location)
        reports.append(out)
    return {
        "label": d.label,
        "amounts": "totals over the window in nominal dollars; quote them as written in reported_total",
        "reports": reports,
        "never_in_a_score": True,
        "snapshot_id": d.snapshot_id,
        "data_as_of": d.data_as_of,
        "config_version": d.config_version,
    }


def changes_view(c: ChangeReport) -> dict[str, Any]:
    """The change report as the model sees it: both snapshots and only what differs."""

    def val(v) -> Any:
        return STATUS_WORDS.get(v.status, v.status) if v.value is None else v.value

    return {
        "from_snapshot": c.from_snapshot.model_dump(),
        "to_snapshot": c.to_snapshot.model_dump(),
        "hubs_changed": [
            {
                "hub_id": h.hub_id,
                "hub": h.hub_name,
                "figures": [
                    {"measure": f.label, "unit": f.unit, "window": f.window, "old": val(f.old), "new": val(f.new)}
                    for f in h.figures
                ],
                "rank_changes": [
                    {
                        "ranking": r.ranking,
                        "old_rank": "not ranked" if r.old_rank is None else r.old_rank,
                        "new_rank": "not ranked" if r.new_rank is None else r.new_rank,
                    }
                    for r in h.ranks
                ],
            }
            for h in c.hubs
        ],
        "unchanged_hubs": c.unchanged_hubs,
        "rankings_compared": c.rankings_compared,
        "note": c.note,
    }


def _side_view(side) -> dict[str, Any]:
    out = {"figure": _figure_view(side.figure)}
    if side.scaled is not None:
        out["scaled"] = "not applicable" if side.scaled == "not_applicable" else side.scaled
        out["contribution"] = side.contribution
    return out


def _position_view(p) -> dict[str, Any]:
    out: dict[str, Any] = {"hub_id": p.hub_id, "hub": p.hub_name, "status": p.status.replace("_", " ")}
    if p.status == "ranked":
        out.update({"rank": p.rank, "of_ranked": p.ranked_count, "score": p.score, "tied_with": p.tied_with})
    else:
        out["reason"] = p.not_ranked_reason
    out["location"] = _location_view(p.location)
    return out


def explanation_view(e: Explanation) -> dict[str, Any]:
    """The explanation as the model sees it: positions, per-measure lines and the statement."""
    p = e.parameters_used
    return {
        "ranking": p["ranking"],
        "region": p["region"]["name"],
        "excluded_hazards": p["excluded_hazards"],
        "time_windows": {
            k: {"label": v["label"], "seasons" if k == "winter" else "years": v["periods"]}
            for k, v in p["time_windows"].items()
        },
        "hub_a": _position_view(e.hub_a),
        "hub_b": _position_view(e.hub_b) if e.hub_b else None,
        "measures": [
            {
                "id": ln.measure_id,
                "label": ln.label,
                "weight": ln.weight,
                "hub_a": _side_view(ln.hub_a),
                **({"hub_b": _side_view(ln.hub_b)} if ln.hub_b else {}),
                **({"difference": ln.difference} if ln.difference is not None else {}),
            }
            for ln in e.measures
        ],
        "score_difference": e.score_difference,
        "higher_hub": e.higher_hub,
        "tied": e.tied,
        "tie_break": e.tie_break,
        "drivers": e.drivers,
        "statement": e.statement,
        **_gaps_meaning([side.figure for ln in e.measures for side in (ln.hub_a, ln.hub_b) if side]),
        "method": e.method,
        "completeness_rule": p["completeness_rule"],
        "snapshot_id": e.snapshot_id,
        "data_as_of": e.data_as_of,
        "config_version": e.config_version,
    }


# ------------------------------------------------------------------------------ dispatch


def dispatch(cfg: Config, snapshot: Snapshot, name: str, arguments: dict[str, Any] | str) -> ToolResult:
    """Validate and run one tool call against the pinned snapshot."""
    try:
        if name == "list_hubs_and_regions":
            _parse(ListInput, arguments, cfg)
            meta = build_meta(cfg, snapshot).model_dump(mode="json")
            view = {k: v for k, v in meta.items() if k != "weights"}
            for hub in view["hubs"]:
                hub.pop("zones", None)  # long lists of NWS zone names; counts are not needed to answer
            return ToolResult(name, True, view, kind="meta", summary=f"{len(meta['hubs'])} hubs")
        if name == "rank_hubs":
            inp = _parse(RankHubsInput, arguments, cfg)
            assert isinstance(inp, RankHubsInput)
            notes = _check_rank(cfg, inp)
            result = rank(cfg, snapshot, inp.group, inp.region, inp.exclude_hazards, inp.window, inp.year)
            query = inp.model_dump()
            notes += reporting_notes(result.model_dump(mode="json"))
            return ToolResult(
                name,
                True,
                _with_notes(ranking_view(result), notes),
                kind="ranking",
                result=result.model_dump(mode="json"),
                query=query,
                summary=f"{len(result.rows)} ranked, {len(result.not_ranked)} not ranked: "
                + ", ".join(row.hub_id for row in result.rows),
                notes=notes,
            )
        if name == "get_hub_figures":
            inp = _parse(FiguresInput, arguments, cfg)
            assert isinstance(inp, FiguresInput)
            notes = _check_window(cfg, inp)
            if not inp.measures:
                raise ToolInputError("name at least one measure", available_measures(cfg))
            try:
                lk = lookup(cfg, snapshot, inp.hub_id, inp.measures, inp.window, inp.year)
            except UnknownHub as exc:
                raise ToolInputError(exc.args[0], [h.id for h in cfg.hubs], exc.hubs) from exc
            except UnknownMeasure as exc:
                raise ToolInputError(exc.args[0], available_measures(cfg)) from exc
            except WindowError as exc:
                raise ToolInputError(str(exc)) from exc
            notes += reporting_notes(lk.model_dump(mode="json"))
            return ToolResult(
                name,
                True,
                _with_notes(lookup_view(lk), notes),
                kind="figures",
                result=lk.model_dump(mode="json"),
                query=inp.model_dump(),
                summary=f"{lk.hub_id} {lk.window}: "
                + ", ".join(f"{f.measure_id} {f.value if f.value is not None else f.status}" for f in lk.figures),
                notes=notes,
            )
        if name == "compare_hubs":
            inp = _parse(CompareInput, arguments, cfg)
            assert isinstance(inp, CompareInput)
            notes = _check_window(cfg, inp)
            inp.hazards = _resolve_hazards(cfg, inp.hazards, notes)
            try:
                comp = compare(cfg, snapshot, inp.hub_ids, inp.hazards, inp.window, inp.year)
            except UnknownHub as exc:
                raise ToolInputError(exc.args[0], [h.id for h in cfg.hubs], exc.hubs) from exc
            except UnknownHazard as exc:
                raise ToolInputError(exc.args[0], list(cfg.hazards)) from exc
            except WindowError as exc:
                raise ToolInputError(str(exc)) from exc
            notes += reporting_notes(comp.model_dump(mode="json"))
            return ToolResult(
                name,
                True,
                _with_notes(comparison_view(comp), notes),
                kind="comparison",
                result=comp.model_dump(mode="json"),
                query=inp.model_dump(),
                summary=f"{', '.join(comp.query.hubs)} on {', '.join(comp.query.measures)}",
                notes=notes,
            )
        if name == "get_changes":
            inp = _parse(ChangesInput, arguments, cfg)
            assert isinstance(inp, ChangesInput)
            try:
                rep = changes(cfg, snapshot.path.parent, snapshot.snapshot_id, None, inp.hub_id)
            except UnknownHub as exc:
                raise ToolInputError(exc.args[0], [h.id for h in cfg.hubs], exc.hubs) from exc
            except NoEarlierSnapshot as exc:
                msg = exc.args[0]
                return ToolResult(name, True, {"no_earlier_snapshot": True, "message": msg}, kind="info", summary=msg)
            return ToolResult(
                name,
                True,
                changes_view(rep),
                kind="changes",
                result=rep.model_dump(mode="json"),
                query=inp.model_dump(),
                summary=f"changes {rep.from_snapshot.snapshot_id} to {rep.to_snapshot.snapshot_id}: {len(rep.hubs)} hubs changed",
            )
        if name == "get_reported_damage":
            inp = _parse(DamageInput, arguments, cfg)
            assert isinstance(inp, DamageInput)
            notes = _check_window(cfg, inp)
            try:
                dmg = damage(cfg, snapshot, inp.hub_ids, inp.measures, inp.window, inp.year)
            except UnknownHub as exc:
                raise ToolInputError(exc.args[0], [h.id for h in cfg.hubs], exc.hubs) from exc
            except UnknownMeasure as exc:
                raise ToolInputError(exc.args[0], list(cfg.settings.damage.measures)) from exc
            except WindowError as exc:
                raise ToolInputError(str(exc)) from exc
            return ToolResult(
                name,
                True,
                _with_notes(damage_view(dmg), notes),
                kind="damage",
                result=dmg.model_dump(mode="json"),
                query=inp.model_dump(),
                summary=f"damage for {', '.join(dmg.query.hubs)}: {', '.join(dmg.query.measures)}",
                notes=notes,
            )
        if name == "explain_ranking":
            inp = _parse(ExplainInput, arguments, cfg)
            assert isinstance(inp, ExplainInput)
            notes = _check_rank(cfg, inp)
            try:
                expl = explain(
                    cfg, snapshot, inp.hub_id, inp.other_hub_id, inp.group, inp.region, inp.exclude_hazards,
                    inp.window, inp.year,
                )
            except UnknownHub as exc:
                raise ToolInputError(exc.args[0], [h.id for h in cfg.hubs], exc.hubs) from exc
            except HubNotInView as exc:
                raise ToolInputError(exc.args[0], list(cfg.region(inp.region).hubs) if inp.region else None) from exc
            notes += reporting_notes(expl.model_dump(mode="json"))
            return ToolResult(
                name,
                True,
                _with_notes(explanation_view(expl), notes),
                kind="explanation",
                result=expl.model_dump(mode="json"),
                query=inp.model_dump(),
                summary=expl.statement,
                notes=notes,
            )
        if name == "decline":
            inp = _parse(DeclineInput, arguments, cfg)
            assert isinstance(inp, DeclineInput)
            hubs = [h.id for h in cfg.hubs]
            unknown = sorted(set(inp.offer_evidence) - set(hubs))
            if unknown:
                raise ToolInputError(f"unknown hubs {unknown}", hubs, unknown)
            inp.hazards = _resolve_hazards(cfg, inp.hazards, [])
            from northline.assistant.template import refusal_text

            return ToolResult(
                name,
                True,
                {"declined": True, "reason": inp.reason, "text": refusal_text(inp.reason, [h.name for h in cfg.hubs])},
                kind="decline",
                refusal_reason=inp.reason,
                summary=f"declined: {inp.reason}",
                evidence_hubs=list(inp.offer_evidence),
                evidence_hazards=list(inp.hazards),
                places=list(inp.places),
            )
        known = [t["name"] for t in tool_schemas(cfg)]
        raise ToolInputError(f"unknown tool {name!r}", known)
    except ToolInputError as exc:
        output: dict[str, Any] = {"is_error": True, "error": exc.message}
        if exc.valid:
            output["valid"] = exc.valid
        if exc.unknown_hubs:
            output["unknown_hubs"] = exc.unknown_hubs
        output["instruction"] = "Do not guess. Use only the valid values, or say which values are valid."
        return ToolResult(name, False, output, validation=f"error: {exc.message}", summary="invalid input")
