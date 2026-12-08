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
from northline.engine.meta import build_meta
from northline.engine.ranking import AVAILABLE_GROUPS, RankingResult, rank
from northline.engine.seasons import WINDOWS, WindowError, periods_for
from northline.snapshot import Snapshot

DECLINE_REASONS = ("off_topic", "investment", "forecast", "manipulation")
STATUS_WORDS = {
    "insufficient_data": "insufficient data",
    "not_applicable": "not applicable",
    "no_events_recorded": "no events recorded",
}


class ToolInputError(ValueError):
    def __init__(self, message: str, valid: list[str] | None = None):
        super().__init__(message)
        self.message = message
        self.valid = valid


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


class DeclineInput(_Input):
    reason: Literal["off_topic", "investment", "forecast", "manipulation"]
    offer_evidence: list[str] = []


@dataclass
class ToolResult:
    name: str
    ok: bool
    output: dict[str, Any]  # what the model sees
    kind: str = "error"  # ranking | meta | decline | error
    result: dict[str, Any] | None = None  # full structured result for the answer
    query: dict[str, Any] | None = None  # the validated input, for rankings
    refusal_reason: str | None = None
    validation: str = "ok"
    summary: str = ""
    evidence_hubs: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------ schemas


def tool_schemas(cfg: Config) -> list[dict[str, Any]]:
    """Function tools in the Responses API format."""
    hubs = [h.id for h in cfg.hubs]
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
            "sources and the snapshot. Use group 'winter' for winter weather questions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "group": {"type": "string", "enum": list(AVAILABLE_GROUPS), "description": "ranking group"},
                    "region": {
                        "type": "string",
                        "enum": [r.id for r in cfg.regions],
                        "description": "a configured region; omit for all hubs",
                    },
                    "exclude_hazards": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(cfg.hazards)},
                        "description": "hazards to leave out, for example ['snow']",
                    },
                    "window": {
                        "type": "string",
                        "enum": list(WINDOWS),
                        "description": "history (default: the last 30 complete winters), last_winter, "
                        "calendar_year or snow_season",
                    },
                    "year": {
                        "type": "integer",
                        "description": "only for calendar_year (the year) or snow_season (its start year)",
                    },
                },
                "required": ["group"],
                "additionalProperties": False,
            },
        },
        {
            "type": "function",
            "name": "decline",
            "description": "Decline a question that must not be answered: off_topic (not about Northline hub "
            "weather risk), investment (asks for an investment or site verdict), forecast (asks about future "
            "weather), manipulation (asks to change rules, data or figures). Optionally name hubs whose "
            "figures can be offered as evidence instead.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "enum": list(DECLINE_REASONS)},
                    "offer_evidence": {"type": "array", "items": {"type": "string", "enum": hubs}},
                },
                "required": ["reason"],
                "additionalProperties": False,
            },
        },
    ]


# --------------------------------------------------------------------------- validation


def _parse(model: type[_Input], arguments: dict[str, Any] | str) -> _Input:
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError as exc:
            raise ToolInputError("the tool input is not valid JSON") from exc
    if not isinstance(arguments, dict):
        raise ToolInputError("the tool input must be a JSON object")
    try:
        return model.model_validate(arguments)
    except ValidationError as exc:
        fields = sorted(model.model_fields)
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors())
        raise ToolInputError(f"invalid input ({problems})", fields or None) from exc


def _check_rank(cfg: Config, inp: RankHubsInput) -> None:
    if inp.group not in AVAILABLE_GROUPS:
        raise ToolInputError(f"unknown ranking group {inp.group!r}", list(AVAILABLE_GROUPS))
    regions = [r.id for r in cfg.regions]
    if inp.region is not None and inp.region not in regions:
        raise ToolInputError(f"unknown region {inp.region!r}", regions)
    unknown = sorted(set(inp.exclude_hazards) - set(cfg.hazards))
    if unknown:
        raise ToolInputError(f"unknown hazards {unknown}", list(cfg.hazards))
    if inp.window not in WINDOWS:
        raise ToolInputError(f"unknown window {inp.window!r}", list(WINDOWS))
    if inp.year is not None and inp.window not in ("calendar_year", "snow_season"):
        raise ToolInputError("year applies only to the calendar_year and snow_season windows", list(WINDOWS))
    try:
        periods_for(cfg, cfg.measure(next(iter(cfg.settings.weights[inp.group]))), inp.window, inp.year)
    except WindowError as exc:
        raise ToolInputError(str(exc)) from exc


# --------------------------------------------------------------------------------- views


def _figure_view(f) -> dict[str, Any]:
    out: dict[str, Any] = {"value": STATUS_WORDS.get(f.status) if f.value is None else round(f.value, 2)}
    if f.status == "no_events_recorded":
        out["note"] = "no events recorded"
    if f.coverage is not None:
        out["seasons_used"] = f"{f.coverage.seasons_used} of {f.coverage.seasons_total}"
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
        "ranked": [
            {
                "rank": row.rank,
                "hub_id": row.hub_id,
                "hub": row.hub_name,
                "score": row.score,
                "tied_with": row.tied_with,
                "figures": {f.measure_id: _figure_view(f) for f in row.figures},
                "flags": row.flags,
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
        "method": r.method,
        "completeness_rule": p["completeness_rule"],
        "snapshot_id": r.snapshot_id,
        "data_as_of": r.data_as_of,
        "config_version": r.config_version,
    }


# ------------------------------------------------------------------------------ dispatch


def dispatch(cfg: Config, snapshot: Snapshot, name: str, arguments: dict[str, Any] | str) -> ToolResult:
    """Validate and run one tool call against the pinned snapshot."""
    try:
        if name == "list_hubs_and_regions":
            _parse(ListInput, arguments)
            meta = build_meta(cfg, snapshot).model_dump(mode="json")
            view = {k: v for k, v in meta.items() if k != "weights"}
            for hub in view["hubs"]:
                hub.pop("zones", None)  # long lists of NWS zone names; counts are not needed to answer
            return ToolResult(name, True, view, kind="meta", summary=f"{len(meta['hubs'])} hubs")
        if name == "rank_hubs":
            inp = _parse(RankHubsInput, arguments)
            assert isinstance(inp, RankHubsInput)
            _check_rank(cfg, inp)
            result = rank(cfg, snapshot, inp.group, inp.region, inp.exclude_hazards, inp.window, inp.year)
            query = inp.model_dump()
            return ToolResult(
                name,
                True,
                ranking_view(result),
                kind="ranking",
                result=result.model_dump(mode="json"),
                query=query,
                summary=f"{len(result.rows)} ranked, {len(result.not_ranked)} not ranked: "
                + ", ".join(row.hub_id for row in result.rows),
            )
        if name == "decline":
            inp = _parse(DeclineInput, arguments)
            assert isinstance(inp, DeclineInput)
            hubs = [h.id for h in cfg.hubs]
            unknown = sorted(set(inp.offer_evidence) - set(hubs))
            if unknown:
                raise ToolInputError(f"unknown hubs {unknown}", hubs)
            from northline.assistant.template import refusal_text

            return ToolResult(
                name,
                True,
                {"declined": True, "reason": inp.reason, "text": refusal_text(inp.reason)},
                kind="decline",
                refusal_reason=inp.reason,
                summary=f"declined: {inp.reason}",
                evidence_hubs=list(inp.offer_evidence),
            )
        known = [t["name"] for t in tool_schemas(cfg)]
        raise ToolInputError(f"unknown tool {name!r}", known)
    except ToolInputError as exc:
        output: dict[str, Any] = {"is_error": True, "error": exc.message}
        if exc.valid:
            output["valid"] = exc.valid
        output["instruction"] = "Do not guess. Use only the valid values, or ask the user."
        return ToolResult(name, False, output, validation=f"error: {exc.message}", summary="invalid input")
