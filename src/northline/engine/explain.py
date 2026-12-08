"""Explanations of a ranking position (FR-010, US2, data-model.md section 3 Explanation).

An explanation is built from the ranking itself, so every figure, scaled value and weight it
shows is the one the ranking used. For each measure it gives the figure, the scaled value, the
weight and the contribution (weight times scaled value) for one hub, or for two hubs side by
side with the difference in contribution. Applying the shown weights to the shown scaled values
reproduces the order; ties are named with the tie-break rule.

D18: a hub that is not ranked in the view gets its not-ranked reason and its figures, never a
position or a contribution. D19: a measure that does not apply contributes 0 and is shown as
"not_applicable". No damage field is read or returned (D15).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from northline.config import Config
from northline.engine.measures import Figure, Location
from northline.engine.ranking import (
    METHOD,
    NOT_APPLICABLE,
    SCORE_DECIMALS,
    TIE_BREAK_MEASURE,
    NotRankedHub,
    Query,
    RankingRow,
    rank,
)
from northline.snapshot import Snapshot

EXPLAIN_METHOD = (
    "Contribution = weight x scaled value, rounded to 4 decimals; a hub's score is the sum of its "
    "contributions (the sum can differ from the score in the last decimal because of rounding). "
    "The difference column is the first hub's contribution minus the second hub's. "
)


class UnknownHub(KeyError):
    pass


class HubNotInView(KeyError):
    pass


class Position(BaseModel):
    hub_id: str
    hub_name: str
    status: Literal["ranked", "not_ranked"]
    rank: int | None
    ranked_count: int
    score: float | None
    tied_with: list[str]
    not_ranked_reason: str | None
    location: Location


class Side(BaseModel):
    figure: Figure
    scaled: float | Literal["not_applicable"] | None  # None when the hub is not ranked
    contribution: float | None  # 0 for not applicable; None when the hub is not ranked


class MeasureLine(BaseModel):
    measure_id: str
    label: str
    unit: str
    weight: float
    source: str
    hub_a: Side
    hub_b: Side | None
    difference: float | None  # hub_a contribution minus hub_b contribution


class Explanation(BaseModel):
    query: Query
    ranking_query: Query
    parameters_used: dict
    hub_a: Position
    hub_b: Position | None
    measures: list[MeasureLine]
    score_difference: float | None
    higher_hub: str | None  # the hub ranked above the other; None if either is not ranked
    tied: bool
    tie_break: str | None
    drivers: list[str]  # measure IDs: largest contribution (one hub) or largest difference first
    statement: str
    method: str
    snapshot_id: str
    data_as_of: str
    config_version: str


def _position(entry: RankingRow | NotRankedHub, ranked_count: int) -> Position:
    if isinstance(entry, RankingRow):
        return Position(
            hub_id=entry.hub_id,
            hub_name=entry.hub_name,
            status="ranked",
            rank=entry.rank,
            ranked_count=ranked_count,
            score=entry.score,
            tied_with=entry.tied_with,
            not_ranked_reason=None,
            location=entry.location,
        )
    return Position(
        hub_id=entry.hub_id,
        hub_name=entry.hub_name,
        status="not_ranked",
        rank=None,
        ranked_count=ranked_count,
        score=None,
        tied_with=[],
        not_ranked_reason=entry.reason,
        location=entry.location,
    )


def _side(entry: RankingRow | NotRankedHub, measure_id: str, weight: float) -> Side:
    fig = next(f for f in entry.figures if f.measure_id == measure_id)
    if not isinstance(entry, RankingRow):
        return Side(figure=fig, scaled=None, contribution=None)
    scaled = entry.scaled[measure_id]
    contribution = 0.0 if scaled == NOT_APPLICABLE else round(weight * float(scaled), SCORE_DECIMALS)
    return Side(figure=fig, scaled=scaled, contribution=contribution)


def _fmt(x: float) -> str:
    return f"{x:.{SCORE_DECIMALS}f}"


def _place(p: Position) -> str:
    return f"{p.hub_name} is rank {p.rank} of {p.ranked_count} ranked hubs (score {_fmt(p.score)})"  # type: ignore[arg-type]


def explain(
    cfg: Config,
    snapshot: Snapshot,
    hub: str,
    other: str | None = None,
    group: str = "winter",
    region: str | None = None,
    exclude_hazards: list[str] | tuple[str, ...] = (),
    window: str = "history",
    year: int | None = None,
) -> Explanation:
    hub_ids = [h.id for h in cfg.hubs]
    for h in (hub, other):
        if h is not None and h not in hub_ids:
            raise UnknownHub(f"unknown hub {h!r}; valid: {', '.join(hub_ids)}")
    if other == hub:
        raise UnknownHub("the two hubs must be different")

    r = rank(cfg, snapshot, group, region, exclude_hazards, window, year)
    entries: dict[str, RankingRow | NotRankedHub] = {row.hub_id: row for row in r.rows}
    entries.update({nr.hub_id: nr for nr in r.not_ranked})
    for h in (hub, other):
        if h is not None and h not in entries:
            raise HubNotInView(
                f"hub {h!r} is not in the {r.parameters_used['region']['name']} view; "
                f"hubs in this view: {', '.join(r.query.hubs)}"
            )

    a = entries[hub]
    b = entries[other] if other else None
    pos_a = _position(a, len(r.rows))
    pos_b = _position(b, len(r.rows)) if b is not None else None

    labels = {m["id"]: m for m in r.parameters_used["measures"]}
    lines: list[MeasureLine] = []
    for mid in r.query.measures:
        w = r.weights_used[mid]
        side_a = _side(a, mid, w)
        side_b = _side(b, mid, w) if b is not None else None
        diff = None
        if side_b is not None and side_a.contribution is not None and side_b.contribution is not None:
            diff = round(side_a.contribution - side_b.contribution, SCORE_DECIMALS)
        lines.append(
            MeasureLine(
                measure_id=mid,
                label=labels[mid]["label"],
                unit=side_a.figure.unit,
                weight=w,
                source=labels[mid]["source"],
                hub_a=side_a,
                hub_b=side_b,
                difference=diff,
            )
        )

    both_ranked = pos_a.status == "ranked" and (pos_b is None or pos_b.status == "ranked")
    score_difference = None
    higher_hub = None
    tied = False
    tie_break = None
    drivers: list[str] = []
    if pos_b is None:
        if both_ranked:
            drivers = [ln.measure_id for ln in sorted(lines, key=lambda ln: -(ln.hub_a.contribution or 0.0))]
            parts = ", ".join(f"{_name(ln)} {_fmt(ln.hub_a.contribution or 0.0)}" for ln in _by(lines, drivers))
            statement = f"{_place(pos_a)}. Contributions to its score, largest first: {parts}."
            if pos_a.tied_with:
                tied_names = ", ".join(cfg.hub(h).name for h in pos_a.tied_with)
                statement += f" It is tied with {tied_names}. {TIE_RULE}"
        else:
            statement = f"{pos_a.hub_name} is not ranked in this view: {pos_a.not_ranked_reason}."
    elif both_ranked:
        assert pos_a.score is not None and pos_b.score is not None and pos_a.rank and pos_b.rank
        score_difference = round(pos_a.score - pos_b.score, SCORE_DECIMALS)
        upper, lower = (pos_a, pos_b) if pos_a.rank < pos_b.rank else (pos_b, pos_a)
        higher_hub = upper.hub_id
        tied = pos_a.score == pos_b.score
        sign = 1 if upper is pos_a else -1
        drivers = [ln.measure_id for ln in sorted(lines, key=lambda ln: -sign * (ln.difference or 0.0))]
        parts = ", ".join(
            f"{_name(ln)} {sign * (ln.difference or 0.0):+.{SCORE_DECIMALS}f}" for ln in _by(lines, drivers)
        )
        if tied:
            tie_break = _tie_text(upper, lines)
            statement = (
                f"{upper.hub_name} (rank {upper.rank}) and {lower.hub_name} (rank {lower.rank}) are tied on score "
                f"({_fmt(upper.score)}). {tie_break}"  # type: ignore[arg-type]
            )
        else:
            statement = (
                f"{upper.hub_name} (rank {upper.rank}, score {_fmt(upper.score)}) is above {lower.hub_name} "  # type: ignore[arg-type]
                f"(rank {lower.rank}, score {_fmt(lower.score)}) by {_fmt(abs(score_difference))}. "  # type: ignore[arg-type]
                f"Difference in contribution for {upper.hub_name}, largest first: {parts}."
            )
    else:
        reasons = [
            f"{p.hub_name} is not ranked in this view: {p.not_ranked_reason}."
            for p in (pos_a, pos_b)
            if p.status == "not_ranked"
        ]
        ranked = [p for p in (pos_a, pos_b) if p.status == "ranked"]
        statement = " ".join(reasons + [f"{_place(p)}." for p in ranked]) + (
            " Their figures are shown side by side; a hub that is not ranked has no position or score."
        )

    query = r.query.model_copy(update={"kind": "explain", "hubs": [hub] + ([other] if other else [])})
    return Explanation(
        query=query,
        ranking_query=r.query,
        parameters_used=r.parameters_used,
        hub_a=pos_a,
        hub_b=pos_b,
        measures=lines,
        score_difference=score_difference,
        higher_hub=higher_hub,
        tied=tied,
        tie_break=tie_break,
        drivers=drivers,
        statement=statement,
        method=EXPLAIN_METHOD + METHOD,
        snapshot_id=r.snapshot_id,
        data_as_of=r.data_as_of,
        config_version=r.config_version,
    )


def _name(line: MeasureLine) -> str:
    return line.measure_id.replace("_", " ")


def _by(lines: list[MeasureLine], order: list[str]) -> list[MeasureLine]:
    by_id = {ln.measure_id: ln for ln in lines}
    return [by_id[m] for m in order]


TIE_RULE = "Ties are ordered by the higher snow-day average, then hub name."


def _tie_text(upper: Position, lines: list[MeasureLine]) -> str:
    text = f"{TIE_RULE[:-1]}, so {upper.hub_name} is listed first"
    snow = next((ln for ln in lines if ln.measure_id == TIE_BREAK_MEASURE), None)
    if snow is not None and snow.hub_b is not None:
        values = {s.figure.hub_id: s.figure.value for s in (snow.hub_a, snow.hub_b)}
        if None not in values.values():
            other = next(h for h in values if h != upper.hub_id)
            text += f" (snow-day average {values[upper.hub_id]:.2f} vs {values[other]:.2f})"
    return text + "."
