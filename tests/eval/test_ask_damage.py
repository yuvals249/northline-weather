"""Cost and damage questions through `POST /v1/ask` with the scripted provider (T041, D11 to D16, D28).

Fixture stand-ins: alpha for Chicago (its station lies outside its event county, as O'Hare does),
golf for Houston, hotel for Miami, foxtrot for Dallas.
"""

import json

from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
LABEL = "Damage reported for the hub's county or zone (NOAA Storm Events)."


def ask(client, question, conversation_id=None):
    return client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1).json()


def damage_turn(**args):
    return ScriptedTurn(tool_calls=[("get_reported_damage", args)])


def test_flooding_cost_houston_returns_the_labelled_block(make_ask_client):
    text = (
        "Damage reported for Golf's county and zones (NOAA Storm Events, community-wide, not Northline's costs, "
        "not adjusted for inflation): flood records 2021 to 2025 report $1,700,000 in property damage across 4 "
        "records, of which 3 have an amount. Flood totals include flooding and surge caused by hurricanes."
    )
    client, provider, _ = make_ask_client([damage_turn(hub_ids=["golf"], measures=["floods"]), ScriptedTurn(text=text)])
    a = ask(client, "What has flooding cost Golf?")
    expected = client.get("/v1/damage", params={"hubs": "golf", "measures": "floods"}, headers=T1).json()
    assert a["results"] == [{"kind": "damage", "data": expected}]
    assert a["narrative_source"] == "model" and a["guard"]["passed"], a["guard"]
    view = json.loads(next(i for i in provider.requests[1]["history"] if i.get("type") == "function_call_output")["output"])
    assert view["label"].startswith(LABEL) and view["reports"][0]["note"].startswith("Flood totals include")
    assert view["reports"][0]["property"]["reported_total_usd"] == 1700000.0


def test_a_dollar_amount_not_in_a_damage_report_fails_the_guard(make_ask_client):
    turn = damage_turn(hub_ids=["golf"], measures=["floods"])
    for planted, bad in (("about $2.5 million", "$2.5 million"), ("$1,700,001", "$1,700,001"), ("$4 in total", "$4")):
        client, _, _ = make_ask_client([turn, ScriptedTurn(text=f"Flooding cost Golf {planted}.")])
        a = ask(client, "What has flooding cost Golf?")
        assert a["narrative_source"] == "template" and a["guard"]["failed_numbers"] == [bad], planted
        assert a["narrative"].startswith("Reported damage. " + LABEL)
    # rounding in the written unit is allowed
    client, _, _ = make_ask_client([turn, ScriptedTurn(text="Flooding cost Golf about $1.7 million (4 records).")])
    assert ask(client, "What has flooding cost Golf?")["guard"]["passed"]
    # a dollar figure with no damage result at all fails, even if the number appears elsewhere
    rank_turn = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})])
    client, _, _ = make_ask_client([rank_turn, ScriptedTurn(text="Alpha's score is 0.8333, worth $10.")])
    a = ask(client, "Which hubs are worst in winter?")
    assert a["guard"]["failed_numbers"] == ["$10"]


def test_template_damage_text(make_ask_client):
    client, _, _ = make_ask_client(
        [damage_turn(hub_ids=["golf", "foxtrot", "echo"], measures=["hurricanes", "snow_days"]), ScriptedTurn(text=None)]
    )
    n = ask(client, "What have hurricanes and snow cost Golf, Foxtrot and Echo?")["narrative"]
    assert n.startswith("Reported damage. " + LABEL)
    assert "- Golf, hurricanes whose center passed" in n and "property $3,075,000 (2 of 3 records with an amount)" in n
    assert "event IDs 2701, 2702, 2704" in n and "storms: ALPHA 2022-09-28 (2 records), BRAVO 2024-10-09 (1 records)" in n
    assert "1 records not included (outside window 1)" in n
    assert "- Foxtrot, hurricanes whose center passed" in n and "not applicable" in n
    assert "- Echo, days with 1.0 in or more of snowfall" in n and "insufficient data (the station's days are unknown; never $0)" in n
    assert "$0" not in n.replace("never $0", "")


def test_d13_d16_winter_storm_cost_names_station_and_event_county(make_ask_client):
    measures = ["snow_days", "cold_days", "ice_storms"]
    client, _, _ = make_ask_client([damage_turn(hub_ids=["alpha"], measures=measures), ScriptedTurn(text=None)])
    a = ask(client, "What have winter storms cost Alpha?")
    (res,) = a["results"]
    snow = next(r for r in res["data"]["reports"] if r["measure_id"] == "snow_days")
    assert snow["events"][0]["matched_day"] == "2022-12-01"
    loc = snow["location"]
    assert (loc["station_county"], loc["event_county"]) == ("Alpha West County, IL", "Alpha County, IL")
    assert loc["station_id"] in snow["source"]["matched_to"] and loc["event_county"] in snow["source"]["area"]
    assert "2 records not included (no counted day 1, station days unknown 1)" in a["narrative"]
    assert "property $25,000 (2 of 3 records with an amount), crops $0" in a["narrative"]  # ice: 0.00K is $0


def test_d15_damage_only_when_asked(make_ask_client):
    flows = [
        ("Which Midwest hubs get hit worst in winter?", ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "region": "midwest"})])),
        ("How many snow days did Charlie have last year?",
         ScriptedTurn(tool_calls=[("get_hub_figures", {"hub_id": "charlie", "measures": ["snow_days"], "window": "calendar_year"})])),
        ("Hotel vs Golf for hurricanes and flooding?",
         ScriptedTurn(tool_calls=[("compare_hubs", {"hub_ids": ["hotel", "golf"], "hazards": ["hurricane", "flood"]})])),
        ("Why does Foxtrot keep showing up so high?", ScriptedTurn(tool_calls=[("explain_ranking", {"hub_id": "foxtrot", "group": "all"})])),
    ]
    for question, turn in flows:
        client, _, _ = make_ask_client([turn, ScriptedTurn(text=None)])
        a = ask(client, question)
        assert a["results"] and all(r["kind"] != "damage" for r in a["results"]), question
        text = json.dumps(a).lower()
        assert "damage" not in text and "$" not in a["narrative"], question


def test_follow_up_what_did_that_cost(make_ask_client):
    turns = [
        ScriptedTurn(tool_calls=[("get_hub_figures", {"hub_id": "alpha", "measures": ["ice_storms"]})]),
        ScriptedTurn(text=None),
        damage_turn(hub_ids=["alpha"], measures=["ice_storms"]),
        ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns)
    first = ask(client, "How many ice storm days does Alpha get?")
    assert all(r["kind"] != "damage" for r in first["results"])
    second = ask(client, "And what did that cost?", first["conversation_id"])
    assert second["results"][0]["kind"] == "damage" and second["narrative"].startswith("Reported damage. " + LABEL)
    assert second["changed"] == ["hub_id", "hub_ids", "tool"]  # same measure and window, another tool
