"""Deterministic hub ranking (FR-006 to FR-008a, research.md R12, spec D18 and D19).

Each measure is scaled by dividing every hub's figure by the highest figure among all
configured hubs (0 to 1; 0 for everyone if the highest is 0), so a hub's score is the same in
every region view. Every ranked hub is scored on the same measures with the same weights:

- D18: a hub is ranked only if every weighted measure in the view has sufficient data. Any
  other hub is listed under `not_ranked`, with the measures it lacks, the seasons that pass and
  the figures it does have. A blank is never read as zero and weights are never renormalised.
- D19: a measure that configuration marks as not applicable to a hub (hurricanes inland)
  counts as 0 risk and keeps its weight; it is shown as "not_applicable", never as 0.

Ties (equal after rounding to 4 decimals) go to the higher snow-day average, then the hub name,
and are marked. The same inputs always give the same output.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel

from northline.config import Config, Measure
from northline.engine.measures import Figure, Location, figure, location
from northline.engine.seasons import describe_window, periods_for
from northline.snapshot import Snapshot

SCORE_DECIMALS = 4
TIE_BREAK_MEASURE = "snow_days"
NOT_APPLICABLE = "not_applicable"
METHOD = (
    "Each measure is divided by the highest figure for that measure among all configured hubs "
    "(0 to 1). A hub's score is the weighted average of its scaled measures, with the same "
    "weights for every ranked hub. A hub is ranked only if every weighted measure has sufficient "
    "data; other hubs are listed as not ranked, with the reason. A measure that does not apply to "
    "a hub (set in configuration, for example hurricanes inland) counts as 0 risk and is shown as "
    "not applicable. Ties (equal after rounding to 4 decimals) are ordered by the higher snow-day "
    "average, then hub name, and are marked as tied."
)


class UnknownGroup(KeyError):
    pass


class UnknownRegion(KeyError):
    pass


class UnknownHazard(KeyError):
    pass


class Query(BaseModel):
    kind: str = "rank"
    hazard_group: str
    measures: list[str]
    exclude_hazards: list[str]
    hubs: list[str]
    region: str | None
    window: str
    year: int | None
    weights: dict[str, float]


class RankingRow(BaseModel):
    rank: int
    hub_id: str
    hub_name: str
    score: float
    scaled: dict[str, float | Literal["not_applicable"]]
    weights_used: dict[str, float]
    location: Location
    figures: list[Figure]
    flags: list[str]
    tied_with: list[str]


class MissingMeasure(BaseModel):
    measure_id: str
    label: str
    data: str  # "snowfall", "temperature", "Storm Events" or "hurricane track"
    seasons_passing: int
    seasons_total: int
    seasons_needed: int
    season_unit: str  # "winters" or "years"
    passing_seasons: list[str]


class NotRankedHub(BaseModel):
    hub_id: str
    hub_name: str
    reason: str
    missing: list[MissingMeasure]
    location: Location
    figures: list[Figure]


class RankingResult(BaseModel):
    query: Query
    parameters_used: dict
    rows: list[RankingRow]
    weights_used: dict[str, float]
    method: str
    not_ranked: list[NotRankedHub]
    snapshot_id: str
    data_as_of: str
    config_version: str


def groups(cfg: Config) -> list[str]:
    """Ranking groups: the weighted groups in config (winter, all), then one per hazard (D26).
    The API, the CLI help, /v1/meta and the LLM tools all use this list."""
    out = list(cfg.settings.weights)
    out += [h for h in cfg.hazards if h not in out and _hazard_measures(cfg, h)]
    return out


def _hazard_measures(cfg: Config, hazard: str) -> list[str]:
    return [m.id for m in cfg.measures if m.hazard == hazard and not m.report_only]


def group_weights(cfg: Config, group: str) -> dict[str, float]:
    """The configured weights of a group; a single-hazard group weights that hazard's ranked
    measures equally (D26)."""
    if group in cfg.settings.weights:
        return dict(cfg.settings.weights[group])
    if group in cfg.hazards:
        return {m: 1.0 for m in _hazard_measures(cfg, group)}
    raise UnknownGroup(f"unknown ranking group {group!r}; valid: {', '.join(groups(cfg))}")


def _usable(f: Figure) -> bool:
    return f.value is not None and f.status in ("ok", "no_events_recorded")


_DATA = {"SNOW": "snowfall", "TMIN": "temperature", "TMAX": "temperature"}


def _missing(cfg: Config, measure: Measure, f: Figure) -> MissingMeasure:
    total = f.coverage.seasons_total if f.coverage else 0
    return MissingMeasure(
        measure_id=measure.id,
        label=measure.label,
        data=_DATA.get(measure.element or "", "Storm Events" if measure.kind == "events" else "hurricane track"),
        seasons_passing=f.coverage.seasons_used if f.coverage else 0,
        seasons_total=total,
        seasons_needed=math.ceil(cfg.settings.completeness.min_season_share * total - 1e-9),
        season_unit="winters" if measure.period == "winter" else "years",
        passing_seasons=[s.season for s in f.seasons if s.counted],
    )


def _reason(m: MissingMeasure) -> str:
    return (
        f"insufficient {m.data} data: {m.seasons_passing} of {m.seasons_total} {m.season_unit} pass the "
        f"completeness rule ({m.seasons_needed} needed)"
    )


def rank(
    cfg: Config,
    snapshot: Snapshot,
    group: str = "winter",
    region: str | None = None,
    exclude_hazards: list[str] | tuple[str, ...] = (),
    window: str = "history",
    year: int | None = None,
) -> RankingResult:
    group_w = group_weights(cfg, group)
    if region is not None and region not in {r.id for r in cfg.regions}:
        raise UnknownRegion(f"unknown region {region!r}; valid: {', '.join(r.id for r in cfg.regions)}")
    unknown = set(exclude_hazards) - set(cfg.hazards)
    if unknown:
        raise UnknownHazard(f"unknown hazards {sorted(unknown)}; valid: {', '.join(cfg.hazards)}")

    excluded = set(exclude_hazards)
    measure_by_id = {m.id: m for m in cfg.measures}
    weights = {
        mid: w
        for mid, w in sorted(group_w.items())
        if w > 0 and cfg.measure(mid).hazard not in excluded
    }
    if not weights:
        raise UnknownHazard("excluding these hazards leaves nothing to rank")
    measure_ids = list(weights)

    # Figures and scaling over all configured hubs, so scores do not depend on the region view.
    all_figs = {h.id: {mid: figure(cfg, snapshot, h.id, mid, window, year) for mid in measure_ids} for h in cfg.hubs}
    maxima: dict[str, float] = {}
    for mid in measure_ids:
        vals = [all_figs[h][mid].value for h in all_figs if _usable(all_figs[h][mid])]
        maxima[mid] = max(vals) if vals else 0.0

    hub_ids = list(cfg.region(region).hubs) if region else [h.id for h in cfg.hubs]
    total = sum(weights.values())
    rows: list[dict] = []
    not_ranked: list[NotRankedHub] = []
    for hid in hub_ids:
        figs = all_figs[hid]
        missing = [_missing(cfg, cfg.measure(m), figs[m]) for m in measure_ids if figs[m].status == "insufficient_data"]
        if missing:
            not_ranked.append(
                NotRankedHub(
                    hub_id=hid,
                    hub_name=cfg.hub(hid).name,
                    reason="; ".join(_reason(m) for m in missing),
                    missing=missing,
                    location=location(cfg.hub(hid)),
                    figures=[figs[m] for m in measure_ids],
                )
            )
            continue
        scaled: dict[str, float | Literal["not_applicable"]] = {}
        flags: list[str] = []
        score = 0.0
        for mid in measure_ids:
            f = figs[mid]
            if f.status == "not_applicable":  # D19: 0 risk, weight kept, never shown as 0
                scaled[mid] = NOT_APPLICABLE
                flags.append(f"not_applicable:{mid}")
                continue
            value = (f.value / maxima[mid]) if maxima[mid] > 0 else 0.0  # type: ignore[operator]
            scaled[mid] = round(value, SCORE_DECIMALS)
            score += weights[mid] * value
            flags.extend(f"{flag}:{mid}" for flag in f.flags)
        score /= total
        tie_fig = figs.get(TIE_BREAK_MEASURE) or (
            figure(cfg, snapshot, hid, TIE_BREAK_MEASURE, window, year) if TIE_BREAK_MEASURE in measure_by_id else None
        )
        tie_value = tie_fig.value if tie_fig is not None and _usable(tie_fig) else None
        rows.append(
            {
                "hub_id": hid,
                "hub_name": cfg.hub(hid).name,
                "score": round(score, SCORE_DECIMALS),
                "scaled": scaled,
                "figures": [figs[m] for m in measure_ids],
                "flags": flags,
                "tie_value": tie_value,
            }
        )

    normalised = {m: round(w / total, SCORE_DECIMALS) for m, w in weights.items()}
    rows.sort(key=lambda r: (-r["score"], -r["tie_value"] if r["tie_value"] is not None else math.inf, r["hub_name"]))
    result_rows = [
        RankingRow(
            rank=i,
            hub_id=r["hub_id"],
            hub_name=r["hub_name"],
            score=r["score"],
            scaled=r["scaled"],
            weights_used=normalised,
            location=location(cfg.hub(r["hub_id"])),
            figures=r["figures"],
            flags=r["flags"],
            tied_with=[o["hub_id"] for o in rows if o is not r and o["score"] == r["score"]],
        )
        for i, r in enumerate(rows, start=1)
    ]

    periods = periods_for(cfg, cfg.measure(measure_ids[0]), window, year)
    query = Query(
        hazard_group=group,
        measures=measure_ids,
        exclude_hazards=sorted(excluded),
        hubs=hub_ids,
        region=region,
        window=window,
        year=year,
        weights=normalised,
    )
    parameters_used = {
        "ranking": group,
        "region": (
            {"id": region, "name": cfg.region(region).name, "source": cfg.region(region).source, "hubs": hub_ids}
            if region
            else {"id": None, "name": "all hubs", "hubs": hub_ids}
        ),
        "measures": [
            {"id": m, "label": cfg.measure(m).label, "weight": normalised[m], "source": cfg.measure(m).source}
            for m in measure_ids
        ],
        "excluded_hazards": sorted(excluded),
        # excluded hazards that are not part of this ranking: excluding them changes nothing (US5)
        "excluded_not_in_view": sorted(excluded - {cfg.measure(m).hazard for m, w in group_w.items() if w > 0}),
        "time_window": describe_window(periods, window),
        # views mixing winter and calendar-year measures state both windows
        "time_windows": {
            period: describe_window(periods_for(cfg, cfg.measure(m), window, year), window)
            for period, m in sorted({cfg.measure(m).period: m for m in reversed(measure_ids)}.items())
        },
        "completeness_rule": {
            "min_day_share_per_season": cfg.settings.completeness.min_day_share_per_season,
            "min_season_share": cfg.settings.completeness.min_season_share,
            "source": "our assumption, not WMO",
        },
    }
    return RankingResult(
        query=query,
        parameters_used=parameters_used,
        rows=result_rows,
        weights_used=normalised,
        method=METHOD,
        not_ranked=not_ranked,
        snapshot_id=snapshot.snapshot_id,
        data_as_of=snapshot.data_as_of,
        config_version=cfg.version,
    )
