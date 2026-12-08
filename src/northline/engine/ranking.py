"""Deterministic hub ranking (FR-006 to FR-008a, research.md R12).

Each measure is scaled by dividing every hub's figure by the highest figure among all
configured hubs (0 to 1; 0 for everyone if the highest is 0), so a hub's score is the same in
every region view. A hub's score is the weighted average of its scaled measures, with weights
renormalised over the measures that apply to it and have sufficient data. Ties (equal after
rounding to 4 decimals) go to the higher snow-day average, then the hub name, and are marked.
The same inputs always give the same output.
"""

from __future__ import annotations

from pydantic import BaseModel

from northline.config import Config
from northline.engine.measures import Figure, figure
from northline.engine.seasons import describe_window, periods_for
from northline.snapshot import Snapshot

SCORE_DECIMALS = 4
TIE_BREAK_MEASURE = "snow_days"
METHOD = (
    "Each measure is divided by the highest figure for that measure among all configured hubs "
    "(0 to 1). A hub's score is the weighted average of its scaled measures; weights are "
    "renormalised over the measures that apply to the hub and have sufficient data. Ties (equal "
    "after rounding to 4 decimals) are ordered by the higher snow-day average, then hub name, and "
    "are marked as tied."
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
    score: float | None
    scaled: dict[str, float | None]
    weights_used: dict[str, float]
    figures: list[Figure]
    flags: list[str]
    tied_with: list[str]


class ExcludedHub(BaseModel):
    hub_id: str
    reason: str


class RankingResult(BaseModel):
    query: Query
    parameters_used: dict
    rows: list[RankingRow]
    weights_used: dict[str, float]
    method: str
    excluded_hubs: list[ExcludedHub]
    snapshot_id: str
    data_as_of: str
    config_version: str


def groups(cfg: Config) -> list[str]:
    return sorted(cfg.settings.weights)


def _usable(f: Figure) -> bool:
    return f.value is not None and f.status in ("ok", "no_events_recorded")


def rank(
    cfg: Config,
    snapshot: Snapshot,
    group: str = "winter",
    region: str | None = None,
    exclude_hazards: list[str] | tuple[str, ...] = (),
    window: str = "history",
    year: int | None = None,
) -> RankingResult:
    if group not in cfg.settings.weights:
        raise UnknownGroup(f"unknown ranking group {group!r}; valid: {', '.join(groups(cfg))}")
    if region is not None and region not in {r.id for r in cfg.regions}:
        raise UnknownRegion(f"unknown region {region!r}; valid: {', '.join(r.id for r in cfg.regions)}")
    unknown = set(exclude_hazards) - set(cfg.hazards)
    if unknown:
        raise UnknownHazard(f"unknown hazards {sorted(unknown)}; valid: {', '.join(cfg.hazards)}")

    excluded = set(exclude_hazards)
    weights = {
        mid: w for mid, w in sorted(cfg.settings.weights[group].items()) if cfg.measure(mid).hazard not in excluded
    }
    if not weights or all(w == 0 for w in weights.values()):
        raise UnknownHazard("excluding these hazards leaves nothing to rank")
    measure_ids = list(weights)

    # Figures and scaling over all configured hubs, so scores do not depend on the region view.
    all_figs = {h.id: {mid: figure(cfg, snapshot, h.id, mid, window, year) for mid in measure_ids} for h in cfg.hubs}
    maxima: dict[str, float] = {}
    for mid in measure_ids:
        vals = [all_figs[h][mid].value for h in all_figs if _usable(all_figs[h][mid])]
        maxima[mid] = max(vals) if vals else 0.0

    hub_ids = list(cfg.region(region).hubs) if region else [h.id for h in cfg.hubs]
    rows: list[dict] = []
    excluded_hubs: list[ExcludedHub] = []
    for hid in hub_ids:
        figs = all_figs[hid]
        scaled: dict[str, float | None] = {}
        used: dict[str, float] = {}
        flags: list[str] = []
        for mid in measure_ids:
            f = figs[mid]
            if not _usable(f):
                scaled[mid] = None
                flags.append(f"{f.status}:{mid}")
                continue
            scaled[mid] = (f.value / maxima[mid]) if maxima[mid] > 0 else 0.0
            if weights[mid] > 0:
                used[mid] = weights[mid]
            for flag in f.flags:
                flags.append(f"{flag}:{mid}")
        total_w = sum(used.values())
        if total_w == 0:
            excluded_hubs.append(ExcludedHub(hub_id=hid, reason="no measure with sufficient data applies"))
            continue
        score = sum(used[m] * scaled[m] for m in used) / total_w  # type: ignore[operator]
        if set(used) != {m for m, w in weights.items() if w > 0}:
            flags.append("weights_renormalised")
        tie_fig = figure(cfg, snapshot, hid, TIE_BREAK_MEASURE, window, year) if TIE_BREAK_MEASURE in {m.id for m in cfg.measures} else None
        tie_value = tie_fig.value if tie_fig is not None and _usable(tie_fig) else None
        rows.append(
            {
                "hub_id": hid,
                "hub_name": cfg.hub(hid).name,
                "score_raw": score,
                "score": round(score, SCORE_DECIMALS),
                "scaled": {m: (round(v, SCORE_DECIMALS) if v is not None else None) for m, v in scaled.items()},
                "weights_used": {m: round(w / total_w, SCORE_DECIMALS) for m, w in used.items()},
                "figures": [figs[m] for m in measure_ids],
                "flags": flags,
                "tie_value": tie_value,
            }
        )

    rows.sort(key=lambda r: (-r["score"], -(r["tie_value"]) if r["tie_value"] is not None else float("inf"), r["hub_name"]))
    result_rows: list[RankingRow] = []
    for i, r in enumerate(rows, start=1):
        tied = [o["hub_id"] for o in rows if o is not r and o["score"] == r["score"]]
        result_rows.append(
            RankingRow(
                rank=i,
                hub_id=r["hub_id"],
                hub_name=r["hub_name"],
                score=r["score"],
                scaled=r["scaled"],
                weights_used=r["weights_used"],
                figures=r["figures"],
                flags=r["flags"],
                tied_with=tied,
            )
        )

    total = sum(weights.values())
    normalised = {m: round(w / total, SCORE_DECIMALS) for m, w in weights.items()}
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
        "time_window": describe_window(periods, window),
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
        excluded_hubs=excluded_hubs,
        snapshot_id=snapshot.snapshot_id,
        data_as_of=snapshot.data_as_of,
        config_version=cfg.version,
    )
