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
from northline.engine.explain import Explanation, HubNotInView, UnknownHub, explain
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


class ExplainInput(RankHubsInput):
    hub_id: str
    other_hub_id: str | None = None
    group: str = "winter"


class DeclineInput(_Input):
    reason: Literal["off_topic", "investment", "forecast", "manipulation"]
    offer_evidence: list[str] = []


@dataclass
class ToolResult:
    name: str
    ok: bool
    output: dict[str, Any]  # what the model sees
    kind: str = "error"  # ranking | explanation | meta | decline | error
    result: dict[str, Any] | None = None  # full structured result for the answer
    query: dict[str, Any] | None = None  # the validated input, for results
    refusal_reason: str | None = None
    validation: str = "ok"
    summary: str = ""
    evidence_hubs: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------ schemas


def tool_schemas(cfg: Config) -> list[dict[str, Any]]:
    """Function tools in the Responses API format."""
    hubs = [h.id for h in cfg.hubs]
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
            "sources and the snapshot. Use group 'winter' for winter weather questions.",
            "parameters": {
                "type": "object",
                "properties": ranking_params,
                "required": ["group"],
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
                    "hub_id": {"type": "string", "enum": hubs, "description": "the hub to explain"},
                    "other_hub_id": {"type": "string", "enum": hubs, "description": "a second hub to compare with"},
                    **ranking_params,
                },
                "required": ["hub_id"],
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


def _ranking_properties(cfg: Config) -> dict[str, Any]:
    """The ranking parameters shared by rank_hubs and explain_ranking."""
    return {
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
            "description": "history (default: the last 30 complete winters), last_winter, calendar_year or snow_season",
        },
        "year": {
            "type": "integer",
            "description": "only for calendar_year (the year) or snow_season (its start year)",
        },
    }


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
        if name == "explain_ranking":
            inp = _parse(ExplainInput, arguments)
            assert isinstance(inp, ExplainInput)
            _check_rank(cfg, inp)
            try:
                expl = explain(
                    cfg, snapshot, inp.hub_id, inp.other_hub_id, inp.group, inp.region, inp.exclude_hazards,
                    inp.window, inp.year,
                )
            except UnknownHub as exc:
                raise ToolInputError(exc.args[0], [h.id for h in cfg.hubs]) from exc
            except HubNotInView as exc:
                raise ToolInputError(exc.args[0], list(cfg.region(inp.region).hubs) if inp.region else None) from exc
            return ToolResult(
                name,
                True,
                explanation_view(expl),
                kind="explanation",
                result=expl.model_dump(mode="json"),
                query=inp.model_dump(),
                summary=expl.statement,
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
