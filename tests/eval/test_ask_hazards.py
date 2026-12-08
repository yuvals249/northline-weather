"""Other-hazard questions through `POST /v1/ask` with the scripted provider (T039, US4, US2, D10, D18, D19).

Fixture stand-ins: hotel for Miami (hurricanes apply, no snowfall data), golf for Houston, foxtrot
for Dallas (heat and severe storms). The real figures are checked in tests/integration.
"""

import json

from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}


def ask(client, question, conversation_id=None):
    return client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1).json()


def tool_outputs(provider, request_index=1):
    return [
        json.loads(i["output"]) for i in provider.requests[request_index]["history"] if i.get("type") == "function_call_output"
    ]


COMPARE = ScriptedTurn(tool_calls=[("compare_hubs", {"hub_ids": ["hotel", "golf"], "hazards": ["hurricane", "flood"]})])


def test_miami_vs_houston_for_hurricanes_and_flooding(make_ask_client):
    text = (
        "Over 2021 to 2025, Golf had more hurricane hits (0.6 per year: ALPHA, BRAVO and CHARLIE) than Hotel "
        "(0.4 per year: ALPHA and DELTA), and more flood days (0.75 vs 0.5 per year, from 4 and 3 Storm Events "
        "records). This compares figures; it is not a ranking."
    )
    client, provider, _ = make_ask_client([COMPARE, ScriptedTurn(text=text)])
    a = ask(client, "Hotel vs Golf for hurricanes and flooding?")
    expected = client.get(
        "/v1/compare", params={"hubs": ["hotel", "golf"], "hazards": ["hurricane", "flood"]}, headers=T1
    ).json()
    assert a["results"] == [{"kind": "comparison", "data": expected}]
    assert a["narrative_source"] == "model" and a["guard"]["passed"], a["guard"]
    assert a["query"] == {"tool": "compare_hubs", "hub_ids": ["hotel", "golf"], "hazards": ["hurricane", "flood"],
                          "window": "history", "year": None}
    # D18: hotel has no snowfall data and is not ranked in winter, yet it is compared in full
    data = a["results"][0]["data"]
    assert all(f["value"] is not None for line in data["measures"] for f in line["figures"])
    # the model saw the storms and record counts behind each figure, and every figure has a source
    (view,) = tool_outputs(provider)
    hurr = next(m for m in view["measures"] if m["id"] == "hurricanes")
    assert hurr["figures"]["hotel"]["storms"] == ["ALPHA (2022-09-28)", "DELTA (2023-08-30)"]
    flood = next(m for m in view["measures"] if m["id"] == "floods")
    assert flood["figures"]["golf"]["event_records"] == 4 and flood["highest"] == ["Golf"]
    assert "damage" not in json.dumps(a).lower()


def test_comparison_template(make_ask_client):
    client, _, _ = make_ask_client([COMPARE, ScriptedTurn(text=None)])
    n = ask(client, "Hotel vs Golf for hurricanes and flooding?")["narrative"]
    assert n.startswith("Comparing Hotel, Golf; 5 calendar years, 2021 to 2025, averaged per year. This is not a ranking.")
    assert "Hotel 0.40 (HURDAT2 covers 5 of 5 years, 5 of 5 seasons pass the completeness rule; hits: ALPHA (2022-09-28)" in n
    assert "Golf 0.75 (Storm Events loaded for 4 of 5 years" in n and "from 4 Storm Events records" in n
    assert "Highest: Golf." in n and "NHC HURDAT2 Atlantic best track, NOAA Storm Events" in n


def test_inland_hub_shows_hurricanes_as_not_applicable(make_ask_client):
    turn = ScriptedTurn(tool_calls=[("compare_hubs", {"hub_ids": ["golf", "alpha"], "hazards": ["hurricane"]})])
    client, provider, _ = make_ask_client([turn, ScriptedTurn(text=None)])
    a = ask(client, "Golf vs Alpha for hurricanes?")
    assert "Alpha not applicable" in a["narrative"] and "Alpha 0.00" not in a["narrative"]
    (view,) = tool_outputs(provider)
    assert view["measures"][0]["figures"]["alpha"]["value"] == "not applicable" and view["measures"][0]["highest"] == []


def test_dallas_why_so_high_is_explained_against_all_hazards(make_ask_client):
    """D10: the all-hazards ranking is explained, the answer says so, names the drivers and gives
    the winter position alongside."""
    turn = ScriptedTurn(
        tool_calls=[
            ("explain_ranking", {"hub_id": "foxtrot", "group": "all"}),
            ("explain_ranking", {"hub_id": "foxtrot", "group": "winter"}),
        ]
    )
    text = (
        "In the all-hazards ranking (equal weights of 0.1429), Foxtrot is rank 2 of 6 (score 0.3629), driven by "
        "heat days (20.0 per year) and severe storm days (0.75 per year), each contributing 0.1429. In the winter "
        "ranking it is rank 4."
    )
    client, provider, _ = make_ask_client([turn, ScriptedTurn(text=text)])
    a = ask(client, "Why does Foxtrot keep showing up so high?")
    assert a["narrative_source"] == "model" and a["guard"]["passed"], a["guard"]
    all_e, winter_e = (r["data"] for r in a["results"])
    assert all_e["ranking_query"]["hazard_group"] == "all" and all_e["drivers"][:2] == ["heat_days", "severe_storms"]
    assert winter_e["ranking_query"]["hazard_group"] == "winter" and winter_e["hub_a"]["rank"] == 4

    client2, _, _ = make_ask_client([turn, ScriptedTurn(text=None)])
    n = ask(client2, "Why does Foxtrot keep showing up so high?")["narrative"]
    assert n.startswith("Explaining the all-hazards ranking for all hubs")
    assert "Foxtrot is rank 2 of 6 ranked hubs (score 0.3629). Contributions to its score, largest first: heat days" in n
    assert "Explaining the winter ranking for all hubs" in n and "Foxtrot is rank 4 of 6 ranked hubs" in n


def test_hurricane_only_ranking_ranks_every_hub(make_ask_client):
    turn = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "hurricane"})])
    client, provider, _ = make_ask_client([turn, ScriptedTurn(text=None)])
    a = ask(client, "Which hubs get the most hurricanes?")
    data = a["results"][0]["data"]
    assert data["not_ranked"] == [] and [r["hub_id"] for r in data["rows"]][:2] == ["golf", "hotel"]
    assert a["narrative"].startswith("Hurricane only ranking for all hubs")
    (view,) = tool_outputs(provider)
    alpha = next(r for r in view["ranked"] if r["hub_id"] == "alpha")
    assert alpha["figures"]["hurricanes"]["value"] == "not applicable"


def test_all_hazards_without_heat_follow_up(make_ask_client):
    turns = [
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all"})]),
        ScriptedTurn(text=None),
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all", "exclude_hazards": ["heat"]})]),
        ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns)
    first = ask(client, "Rank the hubs on all hazards.")
    second = ask(client, "Ok, and without heat?", first["conversation_id"])
    assert second["changed"] == ["exclude_hazards"]
    assert "Excluded hazards: heat." in second["narrative"]
    assert [r["hub_id"] for r in first["results"][0]["data"]["rows"]][:2] == ["alpha", "foxtrot"]
