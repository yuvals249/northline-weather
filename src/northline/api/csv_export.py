"""Ranking CSV (FR-034, contracts/api.md): one row per hub and measure, ranked and not ranked.

Decisions D16, D18 and D19: every row has the station, station county and event county;
not-ranked hubs have "not ranked" and the reason; "insufficient data" and "not applicable" are
written as a status with an empty value, never as 0. No timestamps, so the file is identical for
the same parameters, snapshot and config.
"""

from __future__ import annotations

import csv
import io

from northline.engine.ranking import RankingResult

COLUMNS = [
    "rank", "hub_id", "hub_name", "score", "not_ranked_reason", "tied_with", "measure_id", "measure_label",
    "weight", "value", "unit", "status", "scaled", "seasons_used", "seasons_total", "coverage_share", "period",
    "source_dataset", "station_id", "station_name", "station_county", "event_county", "location_note",
    "ranking", "region", "excluded_hazards", "snapshot_id", "data_as_of", "config_version",
]
STATUS_WORDS = {
    "ok": "ok",
    "insufficient_data": "insufficient data",
    "not_applicable": "not applicable",
    "no_events_recorded": "no events recorded",
}


def ranking_csv(result: RankingResult) -> str:
    p = result.parameters_used
    weights = {m["id"]: m["weight"] for m in p["measures"]}
    labels = {m["id"]: m["label"] for m in p["measures"]}
    common = {
        "ranking": p["ranking"],
        "region": p["region"]["id"] or "all hubs",
        "excluded_hazards": " ".join(p["excluded_hazards"]),
        "snapshot_id": result.snapshot_id,
        "data_as_of": result.data_as_of,
        "config_version": result.config_version,
    }
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()

    def figure_rows(base: dict, figures, scaled: dict | None) -> None:
        for f in figures:
            s = scaled.get(f.measure_id) if scaled else None
            loc = f.location
            writer.writerow(
                {
                    **common,
                    **base,
                    "measure_id": f.measure_id,
                    "measure_label": labels.get(f.measure_id, f.definition.label),
                    "weight": weights.get(f.measure_id, ""),
                    "value": "" if f.value is None else f.value,
                    "unit": f.unit,
                    "status": STATUS_WORDS.get(f.status, f.status),
                    "scaled": "not applicable" if s == "not_applicable" else ("" if s is None else s),
                    "seasons_used": f.coverage.seasons_used if f.coverage else "",
                    "seasons_total": f.coverage.seasons_total if f.coverage else "",
                    "coverage_share": f.coverage.share if f.coverage else "",
                    "period": f.period.label,
                    "source_dataset": f.source.dataset,
                    "station_id": loc.station_id,
                    "station_name": loc.station_name,
                    "station_county": loc.station_county,
                    "event_county": loc.event_county,
                    "location_note": loc.note or "",
                }
            )

    for row in result.rows:
        base = {
            "rank": row.rank,
            "hub_id": row.hub_id,
            "hub_name": row.hub_name,
            "score": row.score,
            "not_ranked_reason": "",
            "tied_with": " ".join(row.tied_with),
        }
        figure_rows(base, row.figures, row.scaled)
    for nr in result.not_ranked:
        base = {
            "rank": "not ranked",
            "hub_id": nr.hub_id,
            "hub_name": nr.hub_name,
            "score": "",
            "not_ranked_reason": nr.reason,
            "tied_with": "",
        }
        figure_rows(base, nr.figures, None)
    return buf.getvalue()
