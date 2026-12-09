"""Single-figure questions through `POST /v1/ask` with the scripted provider (T035, US3).

Fixture hub Charlie stands in for Denver in "How many snow days did Denver have last year?";
the real Denver count is checked on the committed snapshot in tests/integration.
"""

import json

from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
LAST_YEAR = ScriptedTurn(
    tool_calls=[("get_hub_figures", {"hub_id": "charlie", "measures": ["snow_days"], "window": "calendar_year"})]
)


def ask(client, question, conversation_id=None):
    return client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1).json()


def test_last_year_is_calendar_2025_and_winter_is_offered(make_ask_client):
    text = (
        "Charlie had 8 snow days (1.0 in or more) in calendar year 2025 (2025-01-01 to 2025-12-31), with "
        "365 of 365 days reported and 0 missing, at station FX000000003, data as of 2026-11-30. I can also "
        "give winter 2025-26 (2025-11-01 to 2026-03-31) or the July to June snow season."
    )
    client, provider, _ = make_ask_client([LAST_YEAR, ScriptedTurn(text=text)])
    a = ask(client, "How many snow days did Charlie have last year?")
    expected = client.get(
        "/v1/hubs/charlie/figures", params={"measure": "snow_days", "window": "calendar_year"}, headers=T1
    ).json()
    assert a["results"] == [{"kind": "figures", "data": expected}]
    assert a["narrative_source"] == "model" and a["guard"]["passed"], a["guard"]
    assert a["query"] == {
        "tool": "get_hub_figures", "hub_id": "charlie", "measures": ["snow_days"], "window": "calendar_year", "year": None,
    }
    data = a["results"][0]["data"]
    assert data["query"]["year"] == 2025 and data["figures"][0]["value"] == 8.0
    # the model was given the window in words, the coverage and the other windows
    view = json.loads(next(i for i in provider.requests[1]["history"] if i.get("type") == "function_call_output")["output"])
    fig = view["figures"][0]
    assert fig["window"] == "calendar year 2025 (2025-01-01 to 2025-12-31)" and fig["threshold"] == ">= 1 in"
    assert fig["coverage"] == {"days_with_data": 365, "days_in_window": 365, "days_missing": 0}
    assert "winter 2025-26 (2025-11-01 to 2026-03-31)" in view["other_windows"]


def test_template_states_the_window_threshold_station_and_alternatives(make_ask_client):
    client, _, _ = make_ask_client([LAST_YEAR, ScriptedTurn(text=None)])
    a = ask(client, "How many snow days did Charlie have last year?")
    n = a["narrative"]
    assert a["narrative_source"] == "template"
    assert n.startswith("Charlie, calendar year 2025 (2025-01-01 to 2025-12-31):")
    assert "- Days with 1.0 in or more of snowfall: 8.00 days; 365 of 365 days with data, 0 missing" in n
    assert "Station FX000000003" in n and "data as of 2026-11-30" in n
    assert "Also available: " in n and "winter 2025-26 (2025-11-01 to 2026-03-31)" in n


def test_missing_days_are_stated_not_counted_as_no_snow(make_ask_client):
    turn = ScriptedTurn(
        tool_calls=[("get_hub_figures", {"hub_id": "alpha", "measures": ["snow_days"], "window": "calendar_year", "year": 2024})]
    )
    client, _, _ = make_ask_client([turn, ScriptedTurn(text=None)])
    a = ask(client, "How many snow days did Alpha have in 2024?")
    assert "346 of 366 days with data, 20 missing (not counted as 0)" in a["narrative"]
    # a planted figure is replaced by the template
    client2, _, _ = make_ask_client([turn, ScriptedTurn(text="Alpha had 47 snow days in 2024.")])
    b = ask(client2, "How many snow days did Alpha have in 2024?")
    assert b["narrative_source"] == "template" and b["guard"]["failed_numbers"] == ["47"]


def test_d25_day_and_month_numbers_in_dates_are_not_figures(make_ask_client):
    # the tool output holds 2024-12-31 and 2024-01-01, so 12, 31 and 1 used to pass as figures
    turn = ScriptedTurn(
        tool_calls=[("get_hub_figures", {"hub_id": "alpha", "measures": ["snow_days"], "window": "calendar_year", "year": 2024})]
    )
    client, provider, _ = make_ask_client([turn, ScriptedTurn(text="Alpha had 12 snow days in 2024.")])
    a = ask(client, "How many snow days did Alpha have in 2024?")
    out = next(i for i in provider.requests[1]["history"] if i.get("type") == "function_call_output")["output"]
    assert "2024-12-31" in out and a["results"][0]["data"]["figures"][0]["value"] != 12
    assert a["narrative_source"] == "template" and a["guard"]["failed_numbers"] == ["12"]
    # the same dates written whole still pass
    value = a["results"][0]["data"]["figures"][0]["value"]
    good = f"Alpha had {value:g} snow days from 2024-01-01 to 2024-12-31, with 346 of 366 days reported."
    client2, _, _ = make_ask_client([turn, ScriptedTurn(text=good)])
    b = ask(client2, "How many snow days did Alpha have in 2024?")
    assert b["narrative_source"] == "model" and b["guard"]["passed"], b["guard"]


def test_follow_up_changes_only_the_window(make_ask_client):
    turns = [
        LAST_YEAR,
        ScriptedTurn(text=None),
        ScriptedTurn(tool_calls=[("get_hub_figures", {"hub_id": "charlie", "measures": ["snow_days"], "window": "last_winter"})]),
        ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns)
    first = ask(client, "How many snow days did Charlie have last year?")
    second = ask(client, "And last winter?", first["conversation_id"])
    assert second["changed"] == ["window"]
    assert second["narrative"].startswith("Charlie, winter 2025-26 (2025-11-01 to 2026-03-31):")


def test_invalid_lookup_input_lists_valid_values(make_ask_client):
    turn = ScriptedTurn(tool_calls=[("get_hub_figures", {"hub_id": "alpha", "measures": ["rain_days"]})])
    client, provider, _ = make_ask_client([turn, ScriptedTurn(text="I could not get that figure.")])
    a = ask(client, "How many rain days did Alpha have?")
    out = json.loads(next(i for i in provider.requests[1]["history"] if i.get("type") == "function_call_output")["output"])
    assert out["is_error"] and "snow_days" in out["valid"] and "rain_days" not in out["valid"]
    assert a["results"] == []
