"""Build the synthetic test snapshot with designed, hand-checkable values.

Window (tests/fixtures/config/settings.toml): winters 2021-22 to 2025-26, calendar years
2021-2025, snapshot data as of 2026-11-30 (so winter 2026-27 is in progress).

Every expected value used by the tests is written down in EXPECTED below, derived from the
design by hand, not from the engine. Defaults for every day: SNOW 0.0 in, TMIN 30 F, TMAX 60 F.

Winter design (5 seasons; snow days placed from December 1, cold days from January 1):

| hub     | snow days per season      | cold days per season | ice storm days (winter) |
|---------|---------------------------|----------------------|-------------------------|
| alpha   | 10, 12, (9: excluded), 10, 8 | 4 each            | 2023-01-15 (2 zones), 2024-02-10 |
| bravo   | 6 each                    | 8 each               | 2023-12-20              |
| charlie | 8 each                    | 6, 7, 6, 7, 6 (6.4)  | 2025-01-05              |
| delta   | 2 each                    | 0                    | none                    |
| echo    | SNOW never reported       | 0 (TMIN 50)          | none                    |
| foxtrot | 1 in 2022-23 and 2024-25  | 0                    | 2023-02-03              |
| golf    | 0                         | 0                    | none                    |
| hotel   | SNOW never reported       | 0 (TMIN 50)          | none                    |

- alpha winter 2023-24: SNOW is NULL on Feb 1-20, 2024 (132 of 152 days = 86.8% < 90%), so that
  season does not count for snow; alpha's snow average is mean(10, 12, 10, 8) = 10.
- Storm Events year 2021 is not loaded, so winter 2021-22 does not count for event measures and
  calendar-year event coverage is 4 of 5 years.
- bravo and charlie tie on the winter score (both 0.7); charlie ranks first on its higher snow
  average (8 vs 6).

Other hazards (calendar years 2021-2025; Storm Events 2021 not loaded, so event measures average
over 4 years; HURDAT2 covers 1851-2025, so hurricanes average over 5 years):

| hub     | heat days/yr | severe storm days          | flood days                         | hurricane hits      |
|---------|--------------|----------------------------|------------------------------------|---------------------|
| alpha   | 0            | 2023-07-01 (0.25/yr)       | none                               | not applicable      |
| foxtrot | 20           | 3 days, 5 records (0.75/yr) | none                              | not applicable      |
| golf    | 5            | none                       | 3 days, 4 records (0.75/yr)        | 3 (0.6/yr)          |
| hotel   | 0            | none                       | 2 days, 3 records (0.5/yr)         | 2 (0.4/yr)          |

All-hazards view (7 measures at 1/7 each): foxtrot (Dallas-like) is second, driven by heat days
and severe storms (each 1/7 of its score); echo and hotel are not ranked (no snowfall data).
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

from northline.snapshot import SnapshotBuilder

FIXTURE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = FIXTURE_DIR / "config"
SNAPSHOT_ID = "20261130T000000Z"
DATA_AS_OF = "2026-11-30"
FIRST_DAY = date(2021, 1, 1)
LAST_DAY = date(2026, 11, 30)

STATIONS = {
    "alpha": "FX000000001",
    "bravo": "FX000000002",
    "charlie": "FX000000003",
    "delta": "FX000000004",
    "echo": "FX000000005",
    "foxtrot": "FX000000006",
    "golf": "FX000000007",
    "hotel": "FX000000008",
}
WINTERS = [2021, 2022, 2023, 2024, 2025]  # start years of 2021-22 to 2025-26

SNOW_DAYS = {
    "alpha": [10, 12, 9, 10, 8],
    "bravo": [6] * 5,
    "charlie": [8] * 5,
    "delta": [2] * 5,
    "echo": [0] * 5,
    "foxtrot": [0, 1, 0, 1, 0],
    "golf": [0] * 5,
    "hotel": [0] * 5,
}
COLD_DAYS = {
    "alpha": [4] * 5,
    "bravo": [8] * 5,
    "charlie": [6, 7, 6, 7, 6],
    "delta": [0] * 5,
    "echo": [0] * 5,
    "foxtrot": [0] * 5,
    "golf": [0] * 5,
    "hotel": [0] * 5,
}
MEASURABLE_ONLY_DAYS = {"alpha": 5}  # 0.5 in on Nov 15-19 each season (measurable, not a snow day)
ALPHA_SNOW_GAP = (date(2024, 2, 1), date(2024, 2, 20))  # SNOW NULL: season 2023-24 below 90%
IN_PROGRESS_SNOW = {"alpha": [date(2026, 11, 10), date(2026, 11, 11)]}  # winter 2026-27
HEAT_DAYS_PER_YEAR = {"foxtrot": 20, "golf": 5}  # July 1-20 at 102 F / Aug 1-5 at 101 F

# Storm Events records: (event_id, hub, type, begin, end, cz_type, cz_name, property, crops)
# Damage: None = blank in the source ("not reported"); 0.0 = reported zero.
EVENTS = [
    # ice storms (winter measure). 1001 and 1002: one storm, two of alpha's zones, same day.
    (1001, "alpha", "Ice Storm", "2023-01-15", "2023-01-16", "Z", "ALPHA NORTH", 25000.0, None),
    (1002, "alpha", "Ice Storm", "2023-01-15", "2023-01-16", "Z", "ALPHA SOUTH", None, None),
    (1003, "alpha", "Ice Storm", "2024-02-10", "2024-02-10", "Z", "ALPHA NORTH", 0.0, 0.0),
    (1101, "bravo", "Ice Storm", "2023-12-20", "2023-12-21", "Z", "BRAVO", None, None),
    (1201, "charlie", "Ice Storm", "2025-01-05", "2025-01-05", "Z", "CHARLIE", 150000.0, None),
    (1501, "foxtrot", "Ice Storm", "2023-02-03", "2023-02-04", "Z", "FOXTROT", None, None),
    # severe storms: three hail reports on one day count as one event day
    (2001, "alpha", "Thunderstorm Wind", "2023-07-01", "2023-07-01", "C", "ALPHA", 5000.0, None),
    (2501, "foxtrot", "Hail", "2022-05-10", "2022-05-10", "C", "FOXTROT", 10000.0, None),
    (2502, "foxtrot", "Hail", "2022-05-10", "2022-05-10", "C", "FOXTROT", None, None),
    (2503, "foxtrot", "Hail", "2022-05-10", "2022-05-10", "C", "FOXTROT", 2000.0, None),
    (2504, "foxtrot", "Tornado", "2023-04-02", "2023-04-02", "C", "FOXTROT", 1200000.0, 0.0),
    (2505, "foxtrot", "Thunderstorm Wind", "2024-06-01", "2024-06-01", "C", "FOXTROT", None, None),
    # floods: a county Flood and a zone Flash Flood on the same day are one flood day
    (2601, "golf", "Flood", "2022-09-01", "2022-09-02", "C", "GOLF", 1200000.0, None),
    (2602, "golf", "Flash Flood", "2022-09-01", "2022-09-01", "Z", "COASTAL GOLF", None, None),
    (2603, "golf", "Storm Surge/Tide", "2024-09-15", "2024-09-16", "Z", "COASTAL GOLF", 500000.0, None),
    (2604, "golf", "Coastal Flood", "2025-10-10", "2025-10-10", "Z", "COASTAL GOLF", 0.0, None),
    # hurricane and tropical storm records (damage matching only, D12)
    (2701, "golf", "Hurricane (Typhoon)", "2022-09-28", "2022-09-29", "Z", "COASTAL GOLF", 3000000.0, None),
    (2702, "golf", "Tropical Storm", "2022-09-30", "2022-09-30", "Z", "INLAND GOLF", None, None),
    (2703, "golf", "Tropical Storm", "2023-08-01", "2023-08-01", "Z", "COASTAL GOLF", 40000.0, None),
    (2704, "golf", "Tropical Storm", "2024-10-10", "2024-10-10", "Z", "INLAND GOLF", 75000.0, None),
    (2801, "foxtrot", "Tropical Storm", "2022-09-29", "2022-09-29", "Z", "FOXTROT", 60000.0, None),
    # hotel (Miami-like): floods, and hurricane records for its two hits
    (2901, "hotel", "Storm Surge/Tide", "2023-08-30", "2023-08-30", "Z", "COASTAL HOTEL", 250000.0, None),
    (2902, "hotel", "Coastal Flood", "2023-08-30", "2023-08-31", "Z", "COASTAL HOTEL", None, None),
    (2903, "hotel", "Flood", "2025-06-01", "2025-06-02", "C", "HOTEL", 40000.0, None),
    (2904, "hotel", "Hurricane", "2022-09-27", "2022-09-28", "Z", "COASTAL HOTEL", None, None),
    (2905, "hotel", "Hurricane", "2023-08-29", "2023-08-30", "Z", "COASTAL HOTEL", 900000.0, 10000.0),
    # winter, cold and heat records (station-day damage matching only, D13)
    (3001, "alpha", "Winter Storm", "2022-12-01", "2022-12-02", "Z", "ALPHA NORTH", 80000.0, None),
    (3002, "alpha", "Heavy Snow", "2023-03-15", "2023-03-15", "Z", "ALPHA SOUTH", 20000.0, None),
    (3003, "alpha", "Winter Storm", "2024-02-05", "2024-02-05", "Z", "ALPHA NORTH", 30000.0, None),
    (3004, "echo", "Winter Weather", "2023-01-10", "2023-01-10", "Z", "ECHO BEACHES", 10000.0, None),
    (3005, "bravo", "Extreme Cold/Wind Chill", "2024-01-02", "2024-01-03", "Z", "BRAVO", None, 5000.0),
    (3006, "foxtrot", "Excessive Heat", "2023-07-05", "2023-07-06", "Z", "FOXTROT", 0.0, 100000.0),
    (3007, "foxtrot", "Heat", "2023-08-20", "2023-08-20", "Z", "FOXTROT", 1000.0, None),
]
EVENT_YEARS = {2021: False, 2022: True, 2023: True, 2024: True, 2025: True, 2026: True}

# NWS offices (D31): each hub's wfo in tests/fixtures/config/hubs.toml. Every month of a loaded
# year up to the last record has 3 records from elsewhere in the office's area plus the hubs'
# own, except these designed months, in which the office has no records at all (and the hubs
# have none either): golf's office in July 2023 (inside its calendar-year windows) and alpha and
# bravo's office in December 2024 (inside the 2024-25 winter).
OFFICES = {"alpha": "FXA", "bravo": "FXA", "charlie": "FXC", "delta": "FXC", "echo": "FXE", "foxtrot": "FXF",
           "golf": "FXG", "hotel": "FXH"}
OFFICE_GAPS = {("FXG", "2023-07"), ("FXA", "2024-12")}
LAST_EVENT_MONTH = "2026-11"


def office_month_rows() -> list[tuple[str, str, int]]:
    rows = []
    for wfo in sorted(set(OFFICES.values())):
        for year, loaded in EVENT_YEARS.items():
            for m in range(1, 13):
                month = f"{year}-{m:02d}"
                if not loaded or month > LAST_EVENT_MONTH:
                    continue
                own = sum(1 for e in EVENTS if OFFICES[e[1]] == wfo and e[3].startswith(month))
                assert not (own and (wfo, month) in OFFICE_GAPS), "a designed gap month must have no records"
                rows.append((wfo, month, 0 if (wfo, month) in OFFICE_GAPS else 3 + own))
    return rows

# (storm_id, name, year, hub, closest_nmi, max_wind_kt, hit_time UTC)
HURRICANE_HITS = [
    ("AL012022", "ALPHA", 2022, "golf", 18.0, 110, "2022-09-28T18:00Z"),
    ("AL022024", "BRAVO", 2024, "golf", 35.5, 80, "2024-10-09T06:00Z"),
    ("AL032024", "CHARLIE", 2024, "golf", 44.0, 65, "2024-10-11T12:00Z"),
    ("AL012022", "ALPHA", 2022, "hotel", 30.0, 90, "2022-09-28T06:00Z"),
    ("AL042023", "DELTA", 2023, "hotel", 12.5, 120, "2023-08-30T03:00Z"),
]
HURDAT2_YEARS = (1851, 2025)

# Hand-derived expectations used by the tests.
EXPECTED = {
    "snow_days_avg": {"alpha": 10.0, "bravo": 6.0, "charlie": 8.0, "delta": 2.0, "foxtrot": 0.4, "golf": 0.0},
    "snow_days_seasons_used": {"alpha": 4, "bravo": 5, "charlie": 5},
    "measurable_avg": {"alpha": 15.0},  # 10 snow days + 5 measurable-only days per counted season
    "cold_days_avg": {"alpha": 4.0, "bravo": 8.0, "charlie": 6.4, "delta": 0.0, "echo": 0.0, "golf": 0.0},
    # ice storm days per season over the 4 counted seasons (2021-22 not counted: 2021 not loaded)
    "ice_storm_days_avg": {"alpha": 0.5, "bravo": 0.25, "charlie": 0.25, "foxtrot": 0.25},
    "ice_storm_record_ids": {"alpha": [1001, 1002, 1003]},
    "no_ice_events": ["delta", "echo", "golf"],
    "winter_scores": {"alpha": 0.8333, "charlie": 0.7, "bravo": 0.7, "foxtrot": 0.18, "delta": 0.0667, "golf": 0.0},
    # D18: echo has no snowfall data, so it is not ranked in any view that weights snow days
    "winter_order": ["alpha", "charlie", "bravo", "foxtrot", "delta", "golf"],
    "winter_not_ranked": ["echo", "hotel"],
    # "without snow": cold and ice at 1/2 each; cold max 8 (bravo), ice max 0.5 (alpha)
    "winter_without_snow_scores": {
        "alpha": 0.75, "bravo": 0.75, "charlie": 0.65, "foxtrot": 0.25, "delta": 0.0, "golf": 0.0, "echo": 0.0,
        "hotel": 0.0,
    },
    # ties on 0.75 and 0.0 go to the higher snow-day average; echo and hotel have none, so they
    # are last, by name (D20)
    "winter_without_snow_order": ["alpha", "bravo", "charlie", "foxtrot", "delta", "golf", "echo", "hotel"],
    "midwest_order": ["alpha", "charlie", "bravo", "delta"],
    "heat_days_avg": {"foxtrot": 20.0, "golf": 5.0, "alpha": 0.0, "hotel": 0.0},
    # event days per loaded year (2022-2025); D14: same-day records are one day
    "severe_storm_days_avg": {"alpha": 0.25, "foxtrot": 0.75, "golf": 0.0},
    "severe_storm_record_ids": {"foxtrot": [2501, 2502, 2503, 2504, 2505]},
    "flood_days_avg": {"golf": 0.75, "hotel": 0.5, "alpha": 0.0},
    "flood_record_ids": {"golf": [2601, 2602, 2603, 2604], "hotel": [2901, 2902, 2903]},
    # hurricane hits per year over 2021-2025
    "hurricane_avg": {"golf": 0.6, "hotel": 0.4},
    "hurricane_storms": {"golf": ["AL012022", "AL022024", "AL032024"], "hotel": ["AL012022", "AL042023"]},
    # all hazards, 7 measures at 1/7 each; maxima: snow 10, cold 8, ice 0.5, heat 20, hurricanes 0.6,
    # floods 0.75, severe storms 0.75. alpha 2.8333/7, foxtrot (0.04+0.5+1+1)/7, golf (0.25+1+1)/7,
    # charlie and bravo 2.1/7 (tied; charlie first on snow), delta 0.2/7
    "all_scores": {
        "alpha": 0.4048, "foxtrot": 0.3629, "golf": 0.3214, "charlie": 0.3, "bravo": 0.3, "delta": 0.0286,
    },
    "all_order": ["alpha", "foxtrot", "golf", "charlie", "bravo", "delta"],
    "all_not_ranked": ["echo", "hotel"],
    "foxtrot_winter_rank": 4,
}


def _season_start_year(d: date) -> int | None:
    if d.month >= 11:
        return d.year
    if d.month <= 3:
        return d.year - 1
    return None


def _daily_values() -> dict[str, dict[date, dict[str, float | None]]]:
    days = [FIRST_DAY + timedelta(n) for n in range((LAST_DAY - FIRST_DAY).days + 1)]
    data: dict[str, dict[date, dict[str, float | None]]] = {}
    for hub in STATIONS:
        tmin_default = 50.0 if hub in ("echo", "hotel") else 30.0
        per_day = {d: {"SNOW": 0.0, "TMIN": tmin_default, "TMAX": 60.0} for d in days}
        if hub in ("echo", "hotel"):
            for d in days:
                per_day[d]["SNOW"] = None
        for i, start_year in enumerate(WINTERS):
            for k in range(SNOW_DAYS[hub][i]):
                per_day[date(start_year, 12, 1) + timedelta(k)]["SNOW"] = 2.0
            for k in range(COLD_DAYS[hub][i]):
                per_day[date(start_year + 1, 1, 1) + timedelta(k)]["TMIN"] = -5.0
            for k in range(MEASURABLE_ONLY_DAYS.get(hub, 0)):
                per_day[date(start_year, 11, 15) + timedelta(k)]["SNOW"] = 0.5
        for d in IN_PROGRESS_SNOW.get(hub, []):
            per_day[d]["SNOW"] = 3.0
        if hub == "alpha":
            d = ALPHA_SNOW_GAP[0]
            while d <= ALPHA_SNOW_GAP[1]:
                per_day[d]["SNOW"] = None
                d += timedelta(1)
        for year in range(2021, 2026):
            n = HEAT_DAYS_PER_YEAR.get(hub, 0)
            start = date(year, 7, 1) if hub == "foxtrot" else date(year, 8, 1)
            for k in range(n):
                per_day[start + timedelta(k)]["TMAX"] = 102.0 if hub == "foxtrot" else 101.0
        data[hub] = per_day
    return data


def build_fixture(root: Path) -> Path:
    """Build the fixture snapshot under `root` and return its directory."""
    with SnapshotBuilder(root, SNAPSHOT_ID) as b:
        conn: sqlite3.Connection = b.conn  # type: ignore[assignment]
        for hub, sid in STATIONS.items():
            conn.execute(
                "INSERT INTO stations VALUES (?, ?, ?, ?, ?, ?)",
                (sid, f"{hub.upper()} TEST AP", 0.0, 0.0, FIRST_DAY.isoformat(), LAST_DAY.isoformat()),
            )
        rows = []
        for hub, per_day in _daily_values().items():
            sid = STATIONS[hub]
            for d, values in per_day.items():
                for element, value in values.items():
                    rows.append((sid, d.isoformat(), element, value, None, None, None))
        conn.executemany("INSERT INTO daily_obs VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        for (eid, hub, etype, begin, end, cz_type, cz_name, prop, crops) in EVENTS:
            conn.execute(
                "INSERT INTO events (event_id, hub_id, event_type, begin_date, end_date, state, cz_type,"
                " cz_fips, cz_name, source_file, damage_property_usd, damage_crops_usd)"
                " VALUES (?, ?, ?, ?, ?, 'TEST', ?, '001', ?, ?, ?, ?)",
                (eid, hub, etype, begin, end, cz_type, cz_name, f"fixture_d{begin[:4]}.csv", prop, crops),
            )
        for year, loaded in EVENT_YEARS.items():
            matched = sum(1 for e in EVENTS if e[3].startswith(str(year))) if loaded else 0
            conn.execute(
                "INSERT INTO event_years VALUES (?, ?, ?, ?)",
                (year, f"fixture_d{year}.csv" if loaded else None, int(loaded), matched),
            )
        conn.executemany("INSERT INTO hurricane_hits VALUES (?, ?, ?, ?, ?, ?, ?)", HURRICANE_HITS)
        conn.executemany("INSERT INTO office_months VALUES (?, ?, ?)", office_month_rows())
        manifest = {
            "created_utc": "2026-11-30T00:00:00Z",
            "data_as_of": DATA_AS_OF,
            "config_version": "fixture",
            "sources": {
                "ghcn_daily": {"url": "fixture", "first_date": FIRST_DAY.isoformat(), "last_date": LAST_DAY.isoformat()},
                "storm_events": {"url": "fixture", "first_date": "2022-01-01", "last_date": DATA_AS_OF},
                "hurdat2": {
                    "url": "fixture", "first_year": HURDAT2_YEARS[0], "last_year": HURDAT2_YEARS[1],
                    "rule": "center within 50 nmi of the hub's station at 64 kt or more",
                },
            },
        }
        return b.publish(manifest)
