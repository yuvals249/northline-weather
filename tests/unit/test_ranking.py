"""Winter ranking: scaling, weights, ties, region, determinism (T013, FR-006-FR-008a, R12)."""

import pytest

from northline.engine.ranking import UnknownRegion, rank
from tests.fixtures.build_fixture import EXPECTED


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
    # delta has no ice storm days; its scaled ice value is 0, not missing
    assert {row.hub_id: row for row in r.rows}["delta"].scaled["ice_storms"] == 0.0


def test_weights_renormalised_and_shown(config, snapshot):
    r = rank(config, snapshot, "winter")
    assert r.weights_used == pytest.approx({"snow_days": 1 / 3, "cold_days": 1 / 3, "ice_storms": 1 / 3}, abs=1e-4)
    echo = {row.hub_id: row for row in r.rows}["echo"]
    assert "snow_days" not in echo.weights_used
    assert echo.weights_used == {"cold_days": 0.5, "ice_storms": 0.5}
    assert "weights_renormalised" in echo.flags and "insufficient_data:snow_days" in echo.flags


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
    assert [m["id"] for m in p["measures"]] == ["cold_days", "ice_storms", "snow_days"]
    assert all(m["source"] for m in p["measures"])
    assert "highest figure" in r.method
    assert r.snapshot_id == snapshot.snapshot_id and r.config_version == config.version
