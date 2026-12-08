"""Explanations through `POST /v1/ask` with the scripted provider (T033, US2, D18, D19).

The fixture's "why is Alpha above Bravo?" stands in for "why is Chicago above Kansas City?"
(the real pair is checked on the committed snapshot in tests/integration/test_real_snapshot.py).
"""

import json

import pytest

from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}


def ask(client, question, conversation_id=None):
    return client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1).json()


def explain_turn(**args):
    return ScriptedTurn(tool_calls=[("explain_ranking", args)])


def test_why_is_one_hub_above_another(make_ask_client):
    text = (
        "In the winter ranking for all hubs, Alpha (score 0.8333) is above Bravo (0.7) by 0.1333. Alpha has "
        "more ice storm days (0.5 vs 0.25 per winter) and snow days (10.0 vs 6.0); Bravo has more cold days "
        "(8.0 vs 4.0). Each measure has weight 0.3333."
    )
    client, provider, _ = make_ask_client([explain_turn(hub_id="alpha", other_hub_id="bravo"), ScriptedTurn(text=text)])
    a = ask(client, "Why is Alpha above Bravo?")
    expected = client.get("/v1/explain", params={"hub": "alpha", "other": "bravo"}, headers=T1).json()

    assert a["results"] == [{"kind": "explanation", "data": expected}]
    assert a["narrative_source"] == "model" and a["narrative"] == text and a["guard"]["passed"]
    assert a["query"] == {
        "tool": "explain_ranking", "group": "winter", "region": None, "exclude_hazards": [], "window": "history",
        "year": None, "hub_id": "alpha", "other_hub_id": "bravo",
    }
    data = a["results"][0]["data"]
    # side by side: each measure for both hubs, the weights, and the source of every figure
    for line in data["measures"]:
        assert line["hub_a"]["figure"]["source"]["dataset"] and line["hub_b"]["figure"]["source"]["dataset"]
        assert line["weight"] == data["ranking_query"]["weights"][line["measure_id"]] and line["source"]
    assert data["higher_hub"] == "alpha" and data["drivers"][0] == "ice_storms"
    # the model saw the explanation view
    out = next(i for i in provider.requests[1]["history"] if i.get("type") == "function_call_output")
    assert json.loads(out["output"])["statement"] == data["statement"]


def test_planted_number_in_an_explanation_falls_back_to_the_template(make_ask_client):
    client, _, _ = make_ask_client(
        [explain_turn(hub_id="alpha", other_hub_id="bravo"), ScriptedTurn(text="Alpha leads by 0.42 on snow.")]
    )
    a = ask(client, "Why is Alpha above Bravo?")
    assert a["narrative_source"] == "template" and a["guard"]["failed_numbers"] == ["0.42"]
    data = a["results"][0]["data"]
    assert a["narrative"].startswith("Explaining the winter ranking for all hubs, 2021-22 to 2025-26 (winters).")
    assert data["statement"] in a["narrative"]
    assert "weight 0.3333: Alpha 10.00 (scaled 1.0000, contribution 0.3333) vs Bravo 6.00" in a["narrative"]


def test_d18_why_is_a_hub_not_in_the_winter_list(make_ask_client):
    client, _, _ = make_ask_client([explain_turn(hub_id="echo"), ScriptedTurn(text=None)])
    a = ask(client, "Why isn't Echo in the winter list?")
    data = a["results"][0]["data"]
    assert data["hub_a"]["status"] == "not_ranked" and data["hub_a"]["rank"] is None
    reason = data["hub_a"]["not_ranked_reason"]
    assert reason.startswith("insufficient snowfall data: 0 of 5 winters pass the completeness rule")
    assert a["narrative_source"] == "template" and f"Echo is not ranked in this view: {reason}." in a["narrative"]
    assert "insufficient data" in a["narrative"] and "rank 7" not in a["narrative"]


def test_d18_view_without_snow_is_explained_in_full(make_ask_client):
    client, _, _ = make_ask_client(
        [explain_turn(hub_id="echo", other_hub_id="alpha", exclude_hazards=["snow"]), ScriptedTurn(text=None)]
    )
    a = ask(client, "Without snow, why is Alpha above Echo?")
    data = a["results"][0]["data"]
    assert data["hub_a"]["status"] == "ranked" and data["hub_b"]["status"] == "ranked"
    assert all(line["difference"] is not None for line in data["measures"])
    assert "without snow" in a["narrative"] and "Alpha (rank 1, score 0.7500) is above Echo" in a["narrative"]


def test_d19_not_applicable_contributes_zero_and_is_labelled(make_ask_client, d19_config_dir):
    client, _, _ = make_ask_client(
        [explain_turn(hub_id="alpha", other_hub_id="bravo"), ScriptedTurn(text=None)], config_dir=d19_config_dir
    )
    a = ask(client, "Why is Alpha where it is compared with Bravo?")
    ice = next(line for line in a["results"][0]["data"]["measures"] if line["measure_id"] == "ice_storms")
    assert ice["hub_a"]["scaled"] == "not_applicable" and ice["hub_a"]["contribution"] == 0.0
    assert "Alpha not applicable (scaled not applicable, contribution 0.0000)" in a["narrative"]
    # weights are the same for both hubs: no renormalisation
    assert {line["weight"] for line in a["results"][0]["data"]["measures"]} == {0.3333}


def test_follow_up_from_a_ranking_to_an_explanation(make_ask_client):
    turns = [
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "region": "midwest"})]),
        ScriptedTurn(text=None),
        explain_turn(hub_id="charlie", other_hub_id="bravo", region="midwest"),
        ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns)
    first = ask(client, "Which Midwest hubs are worst in winter?")
    second = ask(client, "Why is Charlie above Bravo?", first["conversation_id"])
    assert second["changed"] == ["hub_id", "other_hub_id", "tool"]
    data = second["results"][0]["data"]
    assert data["tied"] and data["ranking_query"]["region"] == "midwest"
    assert "snow-day average 8.00 vs 6.00" in second["narrative"]


@pytest.mark.parametrize(
    "params,status,valid",
    [
        ({"hub": "nowhere"}, 404, "alpha"),
        ({"hub": "golf", "region": "midwest"}, 404, "delta"),
        ({"hub": "alpha", "region": "northeast"}, 404, "midwest"),
        ({"hub": "alpha", "group": "summer"}, 404, "winter"),
        ({"hub": "alpha", "window": "decade"}, 400, "history"),
    ],
)
def test_explain_endpoint_errors(api_client, params, status, valid):
    resp = api_client.get("/v1/explain", params=params, headers=T1)
    assert resp.status_code == status and valid in resp.json()["valid"]


def test_explain_endpoint_is_repeatable_and_needs_a_token(api_client):
    params = {"hub": "alpha", "other": "charlie", "region": "midwest"}
    first = api_client.get("/v1/explain", params=params, headers=T1)
    assert first.status_code == 200 and first.content == api_client.get("/v1/explain", params=params, headers=T1).content
    assert api_client.get("/v1/explain", params=params).status_code == 401
