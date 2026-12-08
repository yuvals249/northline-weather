"""Regression tests for the pilot failures (T015, FR-037), offline parts of the first two cases.

(a) "LA blanks": the pilot read blank snowfall as zero and called Los Angeles safest.
(b) "two top threes": two analysts asking the same question got different top threes.
"""

from northline.engine.measures import figure
from northline.engine.ranking import rank

T1 = {"Authorization": "Bearer token-one"}
T2 = {"Authorization": "Bearer token-two"}


def test_a_blank_snowfall_is_insufficient_data_not_zero(config, snapshot):
    f = figure(config, snapshot, "echo", "snow_days")  # echo's station reports no snowfall at all
    assert f.status == "insufficient_data"
    assert f.value is None
    assert f.coverage.valid_days == 0


def test_a_blank_snowfall_never_drives_the_ranking(config, snapshot):
    """D18: a hub without snowfall data is not ranked at all, so it can never look safest."""
    r = rank(config, snapshot, "winter")
    assert "echo" not in {row.hub_id for row in r.rows}
    (echo,) = [nr for nr in r.not_ranked if nr.hub_id == "echo"]
    assert echo.reason.startswith("insufficient snowfall data")
    snow_fig = next(f for f in echo.figures if f.measure_id == "snow_days")
    assert snow_fig.value is None and snow_fig.status == "insufficient_data"


def test_a_zero_snowfall_is_backed_by_recorded_zeros(config, snapshot):
    f = figure(config, snapshot, "golf", "snow_days")
    assert f.status == "ok" and f.value == 0
    station = config.hub("golf").active_station_id
    for season in f.seasons:
        assert season.counted
        assert season.valid_days / season.expected_days >= config.settings.completeness.min_day_share_per_season
    recorded_zeros = snapshot.conn.execute(
        "SELECT COUNT(*) FROM daily_obs WHERE station_id = ? AND element = 'SNOW' AND value = 0", (station,)
    ).fetchone()[0]
    assert recorded_zeros >= f.coverage.valid_days


def test_b_two_users_same_parameters_same_top_three(api_client):
    params = {"region": "midwest"}
    one = api_client.get("/v1/rankings/winter", params=params, headers=T1).json()
    two = api_client.get("/v1/rankings/winter", params=params, headers=T2).json()
    assert [r["hub_id"] for r in one["rows"][:3]] == [r["hub_id"] for r in two["rows"][:3]]
    assert one == two
    for body in (one, two):
        used = body["parameters_used"]
        assert used["region"]["hubs"] == ["alpha", "bravo", "charlie", "delta"]
        assert [m["id"] for m in used["measures"]] == ["cold_days", "ice_storms", "snow_days"]
        assert used["time_window"]["label"] == "2021-22 to 2025-26"
        assert used["completeness_rule"]["source"] == "our assumption, not WMO"
