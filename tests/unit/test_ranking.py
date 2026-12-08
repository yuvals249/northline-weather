"""Winter ranking: scaling, weights, ties, region, determinism (T013, FR-006-FR-008a, R12)."""

import pytest

from northline.engine.ranking import UnknownRegion, rank
from tests.fixtures.build_fixture import EXPECTED


def _with_hub(config, hub_id, **changes):
    hubs = tuple(h.model_copy(update=changes) if h.id == hub_id else h for h in config.hubs_file.hubs)
    return config.model_copy(update={"hubs_file": config.hubs_file.model_copy(update={"hubs": hubs})})


def test_winter_order_and_scores(config, snapshot):
    r = rank(config, snapshot, "winter")
    assert [row.hub_id for row in r.rows] == EXPECTED["winter_order"]
    for row in r.rows:
        assert row.score == pytest.approx(EXPECTED["winter_scores"][row.hub_id], abs=1e-4)


def test_scaling_divides_by_highest_hub(config, snapshot):
    r = rank(config, snapshot, "winter")
    by_hub = {row.hub_id: row for row in r.rows}
    assert by_hub["alpha"].scaled["snow_days"] == 1.0          # highest snow average
    assert by_hub["bravo"].scaled["snow_days"] == 0.6          # 6 / 10
    assert by_hub["bravo"].scaled["cold_days"] == 1.0          # highest cold average
    assert by_hub["charlie"].scaled["cold_days"] == 0.8        # 6.4 / 8
    assert by_hub["golf"].scaled["ice_storms"] == 0.0


def test_zero_maximum_scales_to_zero(config, snapshot):
    r = rank(config, snapshot, "winter", region="midwest")
    # delta has no ice storm days recorded; its scaled ice value is 0
    assert {row.hub_id: row for row in r.rows}["delta"].scaled["ice_storms"] == 0.0


def test_same_weights_for_every_ranked_hub(config, snapshot):
    r = rank(config, snapshot, "winter")
    assert r.weights_used == pytest.approx({"snow_days": 1 / 3, "cold_days": 1 / 3, "ice_storms": 1 / 3}, abs=1e-4)
    assert all(row.weights_used == r.weights_used for row in r.rows)
    assert not any("renormalised" in flag for row in r.rows for flag in row.flags)


def test_d18_hub_missing_a_measure_is_not_ranked_with_reason(config, snapshot):
    r = rank(config, snapshot, "winter")
    assert [nr.hub_id for nr in r.not_ranked] == EXPECTED["winter_not_ranked"]
    echo = r.not_ranked[0]
    assert echo.reason == "insufficient snowfall data: 0 of 5 winters pass the completeness rule (4 needed)"
    (missing,) = echo.missing
    assert (missing.measure_id, missing.seasons_passing, missing.seasons_needed) == ("snow_days", 0, 4)
    assert missing.passing_seasons == []
    figs = {f.measure_id: f for f in echo.figures}  # the figures it does have
    assert figs["snow_days"].value is None and figs["snow_days"].status == "insufficient_data"
    assert figs["cold_days"].value == 0.0 and figs["ice_storms"].status == "no_events_recorded"


def test_d18_without_snow_ranks_every_hub(config, snapshot):
    r = rank(config, snapshot, "winter", exclude_hazards=["snow"])
    assert r.query.measures == ["cold_days", "ice_storms"]
    assert r.not_ranked == []
    assert [row.hub_id for row in r.rows] == EXPECTED["winter_without_snow_order"]
    for row in r.rows:
        assert row.score == pytest.approx(EXPECTED["winter_without_snow_scores"][row.hub_id], abs=1e-4)


def test_d18_without_heat_keeps_the_snowfall_requirement(config, snapshot):
    # hurricanes are excluded too until hurricane hits are computed (T040)
    r = rank(config, snapshot, "all", exclude_hazards=["heat", "hurricane"])
    assert "heat_days" not in r.query.measures and "snow_days" in r.query.measures
    assert [nr.hub_id for nr in r.not_ranked] == ["echo"]
    assert r.not_ranked[0].reason.startswith("insufficient snowfall data")
    assert len(r.rows) == 6


def test_d19_not_applicable_counts_as_zero_and_keeps_its_weight(config, snapshot):
    cfg = _with_hub(config, "alpha", hazards_not_applicable=("hurricane", "ice"))
    r = rank(cfg, snapshot, "winter")
    alpha = {row.hub_id: row for row in r.rows}["alpha"]
    assert alpha.scaled["ice_storms"] == "not_applicable"
    assert alpha.weights_used == r.weights_used  # weight kept, not renormalised
    # (snow 10/10 + cold 4/8 + not applicable 0) / 3; renormalising would give 0.75
    assert alpha.score == pytest.approx(0.5, abs=1e-4)
    fig = next(f for f in alpha.figures if f.measure_id == "ice_storms")
    assert fig.status == "not_applicable" and fig.value is None
    assert '"ice_storms":"not_applicable"' in alpha.model_dump_json()  # shown as not applicable, never 0


def test_ties_broken_by_snow_then_marked(config, snapshot):
    r = rank(config, snapshot, "winter")
    by_hub = {row.hub_id: row for row in r.rows}
    assert by_hub["charlie"].score == by_hub["bravo"].score
    assert by_hub["charlie"].rank < by_hub["bravo"].rank  # higher snow-day average (8 vs 6)
    assert by_hub["charlie"].tied_with == ["bravo"] and by_hub["bravo"].tied_with == ["charlie"]


def test_region_returns_only_its_hubs_with_same_scores(config, snapshot):
    full = {row.hub_id: row.score for row in rank(config, snapshot, "winter").rows}
    mw = rank(config, snapshot, "winter", region="midwest")
    assert [row.hub_id for row in mw.rows] == EXPECTED["midwest_order"]
    for row in mw.rows:
        assert row.score == full[row.hub_id]  # a hub's score does not depend on the region view
    assert mw.parameters_used["region"]["hubs"] == ["alpha", "bravo", "charlie", "delta"]


def test_unknown_region(config, snapshot):
    with pytest.raises(UnknownRegion, match="valid: midwest"):
        rank(config, snapshot, "winter", region="northeast")


def test_twenty_runs_identical(config, snapshot):
    first = rank(config, snapshot, "winter", region="midwest").model_dump_json()
    for _ in range(19):
        assert rank(config, snapshot, "winter", region="midwest").model_dump_json() == first


def test_parameters_and_method_are_shown(config, snapshot):
    r = rank(config, snapshot, "winter")
    p = r.parameters_used
    assert p["time_window"]["label"] == "2021-22 to 2025-26"
    assert list(p["time_windows"]) == ["winter"]
    mixed = rank(config, snapshot, "all", exclude_hazards=["hurricane"]).parameters_used["time_windows"]
    assert {k: v["label"] for k, v in mixed.items()} == {"calendar_year": "2021 to 2025", "winter": "2021-22 to 2025-26"}
    assert [m["id"] for m in p["measures"]] == ["cold_days", "ice_storms", "snow_days"]
    assert all(m["source"] for m in p["measures"])
    assert "highest figure" in r.method
    assert r.snapshot_id == snapshot.snapshot_id and r.config_version == config.version


def test_d18_view_without_snowfall_is_not_blocked(config, snapshot):
    """Dana's Miami vs Houston (hurricanes and flooding): a snowfall gap does not block it.

    Hurricane hits come with T040, so the fixture check uses floods and severe storms only.
    """
    r = rank(config, snapshot, "all", exclude_hazards=["snow", "extreme_cold", "ice", "heat", "hurricane"])
    assert r.query.measures == ["floods", "severe_storms"]
    assert r.not_ranked == [] and "echo" in {row.hub_id for row in r.rows}
