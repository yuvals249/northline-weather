"""Ranking CSV (FR-034, contracts/api.md): one row per hub and measure, ranked and not ranked.

Decisions D16, D18 and D19: every row has the station, station county and event county;
not-ranked hubs have "not ranked" and the reason; "insufficient data" and "not applicable" are
written as a status with an empty value, never as 0. No timestamps, so the file is identical for
the same parameters, snapshot and config.

Data-coverage columns (D33), appended after the original columns so existing column positions
do not move: the reason a hazard is not applicable (D29), the backup station and the days it
filled (D29), and for Storm Events figures the hub's NWS office, how many months of the window
it has no records at all, and which, each with the office's usual count for that calendar month
(D31, D35). They repeat on each row of the figure they describe, so filtering keeps them.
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
    # data coverage (D33)
    "not_applicable_reason", "backup_station", "backup_days_filled",
    "nws_office", "office_months_without_records", "office_months_in_window", "office_gap_months",
    # D65: a known change in how the source reported this hub's records of this measure
    "reporting_change_since", "reporting_change",
]
STATUS_WORDS = {
    "ok": "ok",
    "insufficient_data": "insufficient data",
    "not_applicable": "not applicable",
    "no_events_recorded": "no events recorded",
}


def coverage_columns(f) -> dict:
    b = f.source.backup_station
    g = f.coverage.office_gaps if f.coverage else None
    return {
        "not_applicable_reason": f.source.reason or "",
        "backup_station": f"{b.station_id} {b.station_name} ({b.station_county}, {b.distance_km:g} km)" if b else "",
        "backup_days_filled": b.days_filled if b else "",
        "nws_office": g.wfo if g else "",
        "office_months_without_records": len(g.months) if g else "",
        "office_months_in_window": g.months_in_window if g else "",
        "office_gap_months": "; ".join(f"{m} (usually {g.usual_records[m]:g})" for m in g.months) if g else "",
        "reporting_change_since": f.reporting_change.start_year if f.reporting_change else "",
        "reporting_change": f.reporting_change.note if f.reporting_change else "",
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
                    **coverage_columns(f),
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
