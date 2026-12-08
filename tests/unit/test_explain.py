"""Explanations (T033, FR-010, US2): figures equal the ranking's, and the shown weights applied to
the shown scaled values reproduce the order. D18: a not-ranked hub gets its reason, never a
position. D19: a measure that does not apply contributes 0 and is labelled "not_applicable"."""

from itertools import permutations

import pytest

from northline.engine.explain import HubNotInView, UnknownHub, explain
from northline.engine.ranking import rank
from tests.fixtures.build_fixture import EXPECTED
from tests.unit.test_ranking import _with_hub

RANKED = EXPECTED["winter_order"]


def _recomputed(e, side: str) -> float:
    """The shown weights applied to the shown scaled values, as a reader would do it."""
    total = 0.0
    for line in e.measures:
        scaled = getattr(line, side).scaled
        total += 0.0 if scaled == "not_applicable" else line.weight * scaled
    return total


@pytest.mark.parametrize("a,b", list(permutations(RANKED, 2)))
def test_every_pair_uses_the_ranking_figures_and_reproduces_the_order(config, snapshot, a, b):
    r = rank(config, snapshot, "winter")
    rows = {row.hub_id: row for row in r.rows}
    e = explain(config, snapshot, a, b)

    assert e.ranking_query == r.query and e.query.kind == "explain" and e.query.hubs == [a, b]
    assert [ln.measure_id for ln in e.measures] == r.query.measures
    for line in e.measures:
        assert line.weight == r.weights_used[line.measure_id]  # the same weights for both hubs, D18
        for hub, side in ((a, line.hub_a), (b, line.hub_b)):
            ranked_fig = next(f for f in rows[hub].figures if f.measure_id == line.measure_id)
            assert side.figure == ranked_fig
            assert side.scaled == rows[hub].scaled[line.measure_id]
        assert line.difference == pytest.approx(line.hub_a.contribution - line.hub_b.contribution, abs=1e-9)

    upper, lower = (a, b) if rows[a].rank < rows[b].rank else (b, a)
    assert e.higher_hub == upper
    sa, sb = _recomputed(e, "hub_a"), _recomputed(e, "hub_b")
    if rows[a].score == rows[b].score:
        assert e.tied and e.tie_break and abs(sa - sb) < 1e-3
    else:
        assert not e.tied and e.tie_break is None
        assert (sa > sb) == (upper == a)
        assert e.score_difference == pytest.approx(rows[a].score - rows[b].score, abs=1e-4)
    # each hub's contributions add up to its score, up to rounding
    assert sum(ln.hub_a.contribution for ln in e.measures) == pytest.approx(rows[a].score, abs=5e-4)


def test_pair_statement_names_the_order_and_the_drivers(config, snapshot):
    e = explain(config, snapshot, "bravo", "alpha")
    assert e.higher_hub == "alpha" and e.score_difference == pytest.approx(0.7 - 0.8333, abs=1e-4)
    # alpha leads on ice storms (0.5 vs 0.25 days) and snow; bravo leads on cold days
    assert e.drivers == ["ice_storms", "snow_days", "cold_days"]
    assert e.statement.startswith("Alpha (rank 1, score 0.8333) is above Bravo (rank 3, score 0.7000) by 0.1333.")
    assert "ice storms +0.1667" in e.statement and "cold days -0.1667" in e.statement


def test_tie_is_named_with_the_tie_break(config, snapshot):
    e = explain(config, snapshot, "bravo", "charlie")
    assert e.tied and e.higher_hub == "charlie" and e.score_difference == 0.0
    assert "snow-day average 8.00 vs 6.00" in e.tie_break and "Charlie is listed first" in e.tie_break


def test_single_hub_lists_the_measures_driving_its_score(config, snapshot):
    e = explain(config, snapshot, "alpha")
    assert e.hub_b is None and e.hub_a.rank == 1 and e.hub_a.ranked_count == 6
    assert all(ln.hub_b is None and ln.difference is None for ln in e.measures)
    contributions = {ln.measure_id: ln.hub_a.contribution for ln in e.measures}
    # snow 10/10, ice 0.5/0.5, cold 4/8, each at weight 0.3333
    assert contributions == pytest.approx({"snow_days": 0.3333, "ice_storms": 0.3333, "cold_days": 0.1667}, abs=1e-4)
    assert e.drivers[-1] == "cold_days"
    assert e.statement.startswith("Alpha is rank 1 of 6 ranked hubs (score 0.8333).")


def test_d18_not_ranked_hub_gets_its_reason_not_a_position(config, snapshot):
    e = explain(config, snapshot, "echo")
    assert e.hub_a.status == "not_ranked" and e.hub_a.rank is None and e.hub_a.score is None
    assert e.hub_a.not_ranked_reason.startswith("insufficient snowfall data")
    assert e.statement == f"Echo is not ranked in this view: {e.hub_a.not_ranked_reason}."
    assert all(ln.hub_a.scaled is None and ln.hub_a.contribution is None for ln in e.measures)
    snow = next(ln for ln in e.measures if ln.measure_id == "snow_days")
    assert snow.hub_a.figure.value is None and snow.hub_a.figure.status == "insufficient_data"

    pair = explain(config, snapshot, "golf", "echo")
    assert pair.higher_hub is None and pair.score_difference is None and pair.drivers == []
    assert pair.hub_a.rank == 6 and pair.hub_b.status == "not_ranked"
    assert all(ln.difference is None for ln in pair.measures)
    assert "Echo is not ranked in this view" in pair.statement and "Golf is rank 6 of 6" in pair.statement


def test_d18_view_without_snow_explains_the_hub_in_full(config, snapshot):
    # echo is not ranked in the winter view but is in "without snow" (cold and ice only)
    e = explain(config, snapshot, "echo", "alpha", exclude_hazards=["snow"])
    assert e.hub_a.status == "ranked" and e.hub_b.status == "ranked"
    assert [ln.measure_id for ln in e.measures] == ["cold_days", "ice_storms"]
    assert e.higher_hub == "alpha" and e.score_difference == pytest.approx(0.0 - 0.75, abs=1e-4)
    assert all(ln.difference is not None for ln in e.measures)


def test_d19_not_applicable_contributes_zero_with_its_weight(config, snapshot):
    cfg = _with_hub(config, "alpha", hazards_not_applicable=("hurricane", "ice"))
    e = explain(cfg, snapshot, "alpha", "bravo")
    ice = next(ln for ln in e.measures if ln.measure_id == "ice_storms")
    assert ice.hub_a.scaled == "not_applicable" and ice.hub_a.contribution == 0.0
    assert ice.hub_a.figure.status == "not_applicable" and ice.hub_a.figure.value is None
    assert ice.weight == e.measures[0].weight  # weight kept, not renormalised
    assert ice.difference == pytest.approx(-ice.hub_b.contribution)


def test_region_view_and_errors(config, snapshot):
    e = explain(config, snapshot, "charlie", "alpha", region="midwest")
    assert e.hub_a.ranked_count == len(EXPECTED["midwest_order"])
    # scores do not depend on the region view
    assert e.hub_b.score == explain(config, snapshot, "alpha").hub_a.score
    assert [e.hub_a.rank, e.hub_b.rank] == [EXPECTED["midwest_order"].index(h) + 1 for h in ("charlie", "alpha")]
    with pytest.raises(HubNotInView):
        explain(config, snapshot, "golf", region="midwest")
    with pytest.raises(UnknownHub):
        explain(config, snapshot, "nowhere")
    with pytest.raises(UnknownHub):
        explain(config, snapshot, "alpha", "alpha")


def test_explanation_has_no_damage_fields(config, snapshot):
    text = explain(config, snapshot, "alpha", "bravo").model_dump_json()
    assert "damage" not in text and "usd" not in text.lower()
