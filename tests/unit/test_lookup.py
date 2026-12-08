"""Single-figure lookups with explicit windows (T035, US3, FR-005, FR-017, FR-018).

Every value is checked against a direct SQL count on the fixture snapshot, not against the
engine: station measures count days meeting the threshold among days with a value; missing days
are reported in coverage and never counted as days without snow.
"""

from datetime import date

import pytest

from northline.engine.measures import UnknownHub, UnknownMeasure, lookup
from northline.engine.seasons import WindowError
from tests.fixtures.build_fixture import STATIONS

ELEMENT = {"snow_days": ("SNOW", ">=", 1.0), "cold_days": ("TMIN", "<=", 0)}
WINDOWS = [
    ("calendar_year", 2025, "2025-01-01", "2025-12-31"),
    ("calendar_year", 2024, "2024-01-01", "2024-12-31"),
    ("last_winter", None, "2025-11-01", "2026-03-31"),
    ("snow_season", 2025, "2025-07-01", "2026-06-30"),
    ("snow_season", 2023, "2023-07-01", "2024-06-30"),
]


def sql_station(snapshot, hub, measure, start, end):
    element, op, threshold = ELEMENT[measure]
    hits, valid = snapshot.conn.execute(
        f"SELECT SUM(CASE WHEN value {op} ? THEN 1 ELSE 0 END), COUNT(value) FROM daily_obs"
        " WHERE station_id = ? AND element = ? AND date BETWEEN ? AND ?",
        (threshold, STATIONS[hub], element, start, end),
    ).fetchone()
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    return (hits or 0), valid, days


@pytest.mark.parametrize("window,year,start,end", WINDOWS)
@pytest.mark.parametrize("hub", sorted(STATIONS))
@pytest.mark.parametrize("measure", sorted(ELEMENT))
def test_station_figure_equals_a_direct_count(config, snapshot, hub, measure, window, year, start, end):
    lk = lookup(config, snapshot, hub, [measure], window, year)
    (f,) = lk.figures
    hits, valid, days = sql_station(snapshot, hub, measure, start, end)
    assert (f.period.start, f.period.end, f.period.seasons) == (start, end, 1)
    assert (f.coverage.valid_days, f.coverage.expected_days, f.coverage.missing_days) == (valid, days, days - valid)
    if valid / days >= config.settings.completeness.min_day_share_per_season:
        assert f.status == "ok" and f.value == hits
    else:  # below the completeness rule: no value, never 0
        assert f.status == "insufficient_data" and f.value is None


def test_missing_days_are_reported_not_counted(config, snapshot):
    # alpha's SNOW is NULL on Feb 1-20, 2024: 346 of 366 days in calendar 2024 (94.5%, still counts)
    (f,) = lookup(config, snapshot, "alpha", ["snow_days"], "calendar_year", 2024).figures
    assert f.status == "ok" and (f.coverage.valid_days, f.coverage.missing_days) == (346, 20)
    hits, _, _ = sql_station(snapshot, "alpha", "snow_days", "2024-01-01", "2024-12-31")
    assert f.value == hits
    # echo never reports snowfall: every day is missing, so there is no value at all
    (e,) = lookup(config, snapshot, "echo", ["snow_days"], "calendar_year", 2025).figures
    assert e.status == "insufficient_data" and e.value is None and e.coverage.missing_days == 365


def test_event_figure_equals_a_direct_count(config, snapshot):
    lk = lookup(config, snapshot, "alpha", ["ice_storms"], "calendar_year", 2023)
    (f,) = lk.figures
    rows = snapshot.conn.execute(
        "SELECT event_id, begin_date FROM events WHERE hub_id = 'alpha' AND event_type = 'Ice Storm'"
        " AND begin_date BETWEEN '2023-01-01' AND '2023-12-31'"
    ).fetchall()
    assert f.value == len({d for _, d in rows}) == 1  # two zone records on one day: one event day (D14)
    assert f.source.record_ids == sorted(eid for eid, _ in rows) == [1001, 1002]
    assert (f.coverage.years_loaded, f.coverage.years_expected) == (1, 1)
    # Storm Events 2021 is not loaded: the year has no value, never 0 events
    (g,) = lookup(config, snapshot, "alpha", ["ice_storms"], "calendar_year", 2021).figures
    assert g.status == "insufficient_data" and g.value is None and g.coverage.years_loaded == 0


def test_last_year_names_the_window_and_offers_the_others(config, snapshot):
    lk = lookup(config, snapshot, "charlie", ["snow_days"], "calendar_year")
    assert lk.query.year == 2025  # the year used is stated, not left implicit
    (f,) = lk.figures
    assert f.period.description == "calendar year 2025 (2025-01-01 to 2025-12-31)"
    assert [o.description for o in lk.alternatives] == [
        "5 winters, 2021-22 to 2025-26 (November to March), averaged per winter",
        "winter 2025-26 (2025-11-01 to 2026-03-31)",
        "snow season 2025-26 (2025-07-01 to 2026-06-30)",
    ]
    other_year = lookup(config, snapshot, "charlie", ["snow_days"], "calendar_year", 2023)
    assert "calendar year 2025 (2025-01-01 to 2025-12-31)" in [o.description for o in other_year.alternatives]


def test_last_winter_is_the_last_complete_winter(config, snapshot):
    (f,) = lookup(config, snapshot, "charlie", ["snow_days"], "last_winter").figures
    assert f.period.label == "2025-26" and f.period.kind == "winter"  # 2026-27 is in progress, never used
    hits, _, _ = sql_station(snapshot, "charlie", "snow_days", "2025-11-01", "2026-03-31")
    assert f.value == hits == 8


def test_history_default_and_all_measures(config, snapshot):
    lk = lookup(config, snapshot, "alpha")
    assert lk.window == "history" and lk.query.measures == [
        "snow_days", "snow_days_measurable", "cold_days", "ice_storms", "heat_days", "floods", "severe_storms"
    ]
    snow = lk.figures[0]
    assert snow.value == 10.0 and snow.period.seasons == 5  # the 5-winter average
    assert snow.period.description == "5 winters, 2021-22 to 2025-26 (November to March), averaged per winter"
    assert lk.location.station_id == STATIONS["alpha"]


def test_lookup_errors(config, snapshot):
    with pytest.raises(UnknownHub):
        lookup(config, snapshot, "nowhere", ["snow_days"])
    with pytest.raises(UnknownMeasure):
        lookup(config, snapshot, "alpha", ["rain_days"])
    with pytest.raises(UnknownMeasure):  # hurricane hits are built with the other hazards (T040)
        lookup(config, snapshot, "alpha", ["hurricanes"])
    with pytest.raises(WindowError):
        lookup(config, snapshot, "alpha", ["snow_days"], "history", 2024)
    with pytest.raises(WindowError):
        lookup(config, snapshot, "alpha", ["snow_days"], "calendar_year", 2026)  # not complete
    with pytest.raises(WindowError):
        lookup(config, snapshot, "alpha", ["snow_days"], "decade")


def test_figures_endpoint(api_client, config, snapshot):
    h = {"Authorization": "Bearer token-one"}
    params = {"measure": ["snow_days", "cold_days"], "window": "calendar_year", "year": 2024}
    resp = api_client.get("/v1/hubs/alpha/figures", params=params, headers=h)
    expected = lookup(config, snapshot, "alpha", ["snow_days", "cold_days"], "calendar_year", 2024)
    assert resp.status_code == 200 and resp.json() == expected.model_dump(mode="json")
    assert resp.content == api_client.get("/v1/hubs/alpha/figures", params=params, headers=h).content
    assert "damage" not in resp.text
    assert api_client.get("/v1/hubs/alpha/figures", params=params).status_code == 401
    bad = api_client.get("/v1/hubs/nowhere/figures", headers=h)
    assert bad.status_code == 404 and "alpha" in bad.json()["valid"]
    bad = api_client.get("/v1/hubs/alpha/figures", params={"measure": "hurricanes"}, headers=h)
    assert bad.status_code == 404 and "snow_days" in bad.json()["valid"]
    assert api_client.get("/v1/hubs/alpha/figures", params={"window": "calendar_year", "year": 1990}, headers=h).status_code == 400
