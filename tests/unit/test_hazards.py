"""Other hazards (T039, US4, FR-011, D7, D8, D9, D14, D18, D19, D26).

Values are checked against EXPECTED in tests/fixtures/build_fixture.py and against direct SQL
counts, not against the engine.
"""

import pytest

from northline.engine.compare import compare
from northline.engine.explain import explain
from northline.engine.measures import figure
from northline.engine.ranking import UnknownGroup, groups, rank
from northline.engine.seasons import WindowError
from tests.fixtures.build_fixture import EXPECTED, HURRICANE_HITS


@pytest.mark.parametrize(
    "measure,expected",
    [
        ("heat_days", EXPECTED["heat_days_avg"]),
        ("severe_storms", EXPECTED["severe_storm_days_avg"]),
        ("floods", EXPECTED["flood_days_avg"]),
        ("hurricanes", EXPECTED["hurricane_avg"]),
    ],
)
def test_counts_match_the_design(config, snapshot, measure, expected):
    for hub, value in expected.items():
        f = figure(config, snapshot, hub, measure)
        assert f.value == pytest.approx(value), (hub, measure)
        assert f.period.kind == "calendar_year" and f.period.seasons == 5  # calendar years 2021-2025


def test_event_days_not_records(config, snapshot):
    # D14: three hail reports on 2022-05-10 are one severe storm day; every record ID is still listed
    f = figure(config, snapshot, "foxtrot", "severe_storms")
    assert f.value == 0.75 and f.source.record_ids == EXPECTED["severe_storm_record_ids"]["foxtrot"]
    assert [s.value for s in f.seasons] == [None, 1, 1, 1, 0]  # 2021 not loaded: no value, never 0
    # a county Flood and a zone Flash Flood on the same day are one flood day
    g = figure(config, snapshot, "golf", "floods")
    assert g.source.record_ids == EXPECTED["flood_record_ids"]["golf"] and [s.value for s in g.seasons][1] == 1
    # Storm Surge/Tide and Coastal Flood count as floods (D8); hurricane and tropical storm records do not
    rows = snapshot.conn.execute(
        "SELECT DISTINCT begin_date FROM events WHERE hub_id = 'golf' AND event_type IN"
        " ('Flood', 'Flash Flood', 'Coastal Flood', 'Storm Surge/Tide') AND begin_date >= '2022-01-01'"
    ).fetchall()
    assert g.value == len(rows) / 4


def test_hurricane_hits_name_their_storms_and_coverage(config, snapshot):
    f = figure(config, snapshot, "golf", "hurricanes")
    assert [s.storm_id for s in f.source.storms] == EXPECTED["hurricane_storms"]["golf"]
    assert [s.name for s in f.source.storms] == ["ALPHA", "BRAVO", "CHARLIE"]
    assert f.source.storms[1].hit_date == "2024-10-09"
    assert f.source.dataset.startswith("NHC HURDAT2") and "50 nmi" in f.source.rule and "64 kt" in f.source.rule
    assert (f.coverage.years_loaded, f.coverage.years_expected) == (5, 5)  # HURDAT2 covers 1851-2025
    assert [s.value for s in f.seasons] == [0, 1, 0, 2, 0]
    # a single year, and a year with no hit: "no events recorded", not insufficient data
    assert figure(config, snapshot, "golf", "hurricanes", "calendar_year", 2024).value == 2
    none = figure(config, snapshot, "hotel", "hurricanes", "calendar_year", 2025)
    assert none.value == 0 and none.status == "no_events_recorded"
    assert len(HURRICANE_HITS) == 5


def test_d19_not_applicable_is_a_word_and_zero_risk_with_its_weight(config, snapshot):
    f = figure(config, snapshot, "alpha", "hurricanes")
    assert f.status == "not_applicable" and f.value is None and f.source.dataset == "configuration"
    r = rank(config, snapshot, "all")
    alpha = next(row for row in r.rows if row.hub_id == "alpha")
    assert alpha.scaled["hurricanes"] == "not_applicable" and "not_applicable:hurricanes" in alpha.flags
    assert r.weights_used["hurricanes"] == r.weights_used["snow_days"] == round(1 / 7, 4)  # weight kept
    # 0 risk: alpha's score is its other six measures over 7, as designed
    assert alpha.score == EXPECTED["all_scores"]["alpha"]


def test_all_hazards_ranking_uses_equal_weights_and_shows_them(config, snapshot):
    r = rank(config, snapshot, "all")
    assert set(r.weights_used.values()) == {0.1429} and len(r.weights_used) == 7
    assert [m["weight"] for m in r.parameters_used["measures"]] == [0.1429] * 7
    assert [row.hub_id for row in r.rows] == EXPECTED["all_order"]
    assert {row.hub_id: row.score for row in r.rows} == EXPECTED["all_scores"]
    # D18: hubs without snowfall data are listed with the reason, never given a position
    assert [nr.hub_id for nr in r.not_ranked] == EXPECTED["all_not_ranked"]
    assert all(nr.reason.startswith("insufficient snowfall data") for nr in r.not_ranked)
    # both windows are stated: winters for the winter measures, calendar years for the others
    assert set(r.parameters_used["time_windows"]) == {"winter", "calendar_year"}


def test_without_heat(config, snapshot):
    r = rank(config, snapshot, "all", exclude_hazards=["heat"])
    assert "heat_days" not in r.weights_used and set(r.weights_used.values()) == {round(1 / 6, 4)}
    assert r.query.exclude_hazards == ["heat"]


def test_d26_single_hazard_rankings_rank_every_hub_with_data(config, snapshot):
    assert groups(config) == [
        "winter", "all", "snow", "extreme_cold", "ice", "heat", "hurricane", "flood", "severe_storms",
    ]
    hurr = rank(config, snapshot, "hurricane")
    assert hurr.weights_used == {"hurricanes": 1.0} and hurr.not_ranked == []
    assert [row.hub_id for row in hurr.rows][:2] == ["golf", "hotel"]  # 0.6 and 0.4 hits per year
    assert all(row.scaled["hurricanes"] == "not_applicable" for row in hurr.rows[2:])  # 0 risk, labelled
    flood = rank(config, snapshot, "flood")
    assert flood.not_ranked == [] and [row.hub_id for row in flood.rows][:2] == ["golf", "hotel"]
    # hotel has no snowfall data, yet it is ranked when snow is not part of the view (D18)
    assert "hotel" in {row.hub_id for row in rank(config, snapshot, "heat").rows}
    # a hazard group with a report-only measure ranks only the ranked measure
    assert rank(config, snapshot, "snow").weights_used == {"snow_days": 1.0}
    with pytest.raises(UnknownGroup):
        rank(config, snapshot, "rain")


def test_dallas_like_hub_is_explained_by_heat_and_severe_storms(config, snapshot):
    e = explain(config, snapshot, "foxtrot", group="all")
    assert e.ranking_query.hazard_group == "all" and e.hub_a.rank == 2
    assert e.drivers[:2] == ["heat_days", "severe_storms"]
    assert e.statement.startswith("Foxtrot is rank 2 of 6 ranked hubs (score 0.3629).")
    assert "heat days" in e.statement and "severe storms" in e.statement
    # its winter position, for the answer to give alongside (D10)
    assert explain(config, snapshot, "foxtrot").hub_a.rank == EXPECTED["foxtrot_winter_rank"]


def test_miami_vs_houston_like_comparison(config, snapshot):
    """D18: the Miami-like hub has no snowfall data and is not ranked in winter or all hazards,
    yet it is compared on hurricanes and floods like any other hub."""
    c = compare(config, snapshot, ["hotel", "golf"], ["hurricane", "flood"])
    assert c.query.measures == ["hurricanes", "floods"] and [h.hub_id for h in c.hubs] == ["hotel", "golf"]
    hurr, flood = c.measures
    assert [f.value for f in hurr.figures] == [0.4, 0.6] and hurr.highest == ["golf"]
    assert [f.value for f in flood.figures] == [0.5, 0.75] and flood.highest == ["golf"]
    assert [st.name for st in hurr.figures[0].source.storms] == ["ALPHA", "DELTA"]
    assert flood.figures[0].source.record_ids == EXPECTED["flood_record_ids"]["hotel"]
    for line in c.measures:
        for f in line.figures:
            assert f.source.dataset and f.location.station_id
    assert "hotel" in EXPECTED["winter_not_ranked"] and "hotel" in EXPECTED["all_not_ranked"]


def test_comparison_shows_not_applicable_and_insufficient_data(config, snapshot):
    c = compare(config, snapshot, ["golf", "alpha", "echo"], ["hurricane", "snow"])
    hurr = next(ln for ln in c.measures if ln.measure_id == "hurricanes")
    assert [f.status for f in hurr.figures] == ["ok", "not_applicable", "not_applicable"]
    assert hurr.highest == []  # only one hub has a usable figure: nothing to compare
    snow = next(ln for ln in c.measures if ln.measure_id == "snow_days")
    assert snow.figures[2].status == "insufficient_data" and snow.figures[2].value is None
    assert snow.highest == ["alpha"]
    assert [ln.measure_id for ln in c.measures] == ["snow_days", "hurricanes"]  # report-only measures left out


def test_compare_defaults_and_errors(config, snapshot):
    c = compare(config, snapshot, ["golf", "hotel"], window="calendar_year")
    assert c.query.year == 2025 and len(c.measures) == 7  # every hazard; the year used is stated
    from northline.engine.measures import UnknownHub
    from northline.engine.ranking import UnknownHazard

    with pytest.raises(UnknownHub):
        compare(config, snapshot, ["golf"])
    with pytest.raises(UnknownHub):
        compare(config, snapshot, ["golf", "nowhere"])
    with pytest.raises(UnknownHazard):
        compare(config, snapshot, ["golf", "hotel"], ["tsunami"])
    with pytest.raises(WindowError):
        compare(config, snapshot, ["golf", "hotel"], window="history", year=2024)


def test_compare_endpoint(api_client, config, snapshot):
    h = {"Authorization": "Bearer token-one"}
    params = {"hubs": ["hotel", "golf"], "hazards": ["hurricane", "flood"]}
    resp = api_client.get("/v1/compare", params=params, headers=h)
    assert resp.status_code == 200
    assert resp.json() == compare(config, snapshot, ["hotel", "golf"], ["hurricane", "flood"]).model_dump(mode="json")
    assert resp.content == api_client.get("/v1/compare", params=params, headers=h).content
    assert "damage" not in resp.text and "usd" not in resp.text.lower()
    assert api_client.get("/v1/compare", params=params).status_code == 401
    bad = api_client.get("/v1/compare", params={"hubs": ["golf", "nowhere"]}, headers=h)
    assert bad.status_code == 404 and "golf" in bad.json()["valid"]
    bad = api_client.get("/v1/compare", params={"hubs": ["golf", "hotel"], "hazards": "tsunami"}, headers=h)
    assert bad.status_code == 404 and "flood" in bad.json()["valid"]


def test_ranking_endpoint_serves_every_group(api_client, config):
    h = {"Authorization": "Bearer token-one"}
    for g in groups(config):
        assert api_client.get(f"/v1/rankings/{g}", headers=h).status_code == 200, g
        assert api_client.get(f"/v1/rankings/{g}.csv", headers=h).status_code == 200, g
    bad = api_client.get("/v1/rankings/rain", headers=h)
    assert bad.status_code == 404 and "hurricane" in bad.json()["valid"]
