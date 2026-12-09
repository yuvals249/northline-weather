"""D63 and D64.

D63: a time window is decided by one rule against the data's coverage, never by the question's
wording. A calendar year or snow season that ends after the last complete one in the data ("this
winter", "this year", "right now", "next winter", "2027") is answered from the history window,
with one note saying so, as a normal answer with a real main query. A year before the data is
still rejected with the valid range. Only a request to predict is a forecast refusal, and its
evidence is that same history answer.

D64: every answer that carries results, refusals with evidence included, goes through one
pipeline: a main query, results the page renders as cards, a badge from reason and basis, and
follow-ups from followups.py. The server's forecast evidence is one main result, never a list
of lookups (a forecast decline naming all 12 hubs gave 12 figure lookups as a text dump).
"""

import re
from pathlib import Path

import pytest

from northline.assistant import followups
from northline.assistant.loop import ALLOWED_PAIRS, RESULT_KINDS
from northline.assistant.prompt import build_instructions
from northline.assistant.providers.base import ProviderError
from northline.assistant.providers.scripted import ScriptedTurn
from northline.assistant.tools import dispatch

T1 = {"Authorization": "Bearer token-one"}
APP_JS = Path(__file__).resolve().parents[2] / "src" / "northline" / "web" / "app.js"
HUBS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]


def ask(client, question):
    resp = client.post("/v1/ask", json={"question": question}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


# --------------------------------------------------------------------------- D63


@pytest.mark.parametrize(
    "tool, args",
    [
        ("rank_hubs", {"group": "winter", "window": "snow_season", "year": 2026}),  # this winter
        ("rank_hubs", {"group": "all", "window": "calendar_year", "year": 2026}),  # this year, right now
        ("explain_ranking", {"hub_id": "alpha", "group": "all", "window": "snow_season", "year": 2027}),  # next winter
        ("get_hub_figures", {"hub_id": "alpha", "measures": ["snow_days"], "window": "calendar_year", "year": 2027}),
        ("compare_hubs", {"hub_ids": ["alpha", "bravo"], "window": "snow_season", "year": 2030}),
        ("get_reported_damage", {"hub_ids": ["alpha"], "window": "calendar_year", "year": 2026}),
    ],
)
def test_d63_a_period_not_complete_in_the_data_is_answered_from_history_with_one_note(config, snapshot, tool, args):
    res = dispatch(config, snapshot, tool, args)
    assert res.ok, res.output
    assert (res.query["window"], res.query["year"]) == ("history", None)
    assert len(res.notes) == 1 and "not complete in the stored data" in res.notes[0]
    assert res.notes[0].endswith("This is history, not a forecast.")
    assert "2021-22 to 2025-26" in res.notes[0] and "2021 to 2025" in res.notes[0]
    plain = dispatch(config, snapshot, tool, {k: v for k, v in args.items() if k not in ("window", "year")})
    assert res.result == plain.result  # exactly the history answer


@pytest.mark.parametrize(
    "args", [{"window": "snow_season", "year": 2025}, {"window": "calendar_year", "year": 2025}, {"window": "last_winter"}]
)
def test_d63_a_period_in_the_data_is_used_as_asked(config, snapshot, args):
    res = dispatch(config, snapshot, "rank_hubs", {"group": "winter", **args})
    assert res.ok and res.query["window"] == args["window"] and res.notes == []


def test_d63_a_year_before_the_data_is_rejected_with_the_range(config, snapshot):
    res = dispatch(config, snapshot, "rank_hubs", {"group": "winter", "window": "calendar_year", "year": 1950})
    assert not res.ok and "between 2021 and 2025" in res.output["error"]


def test_d63_most_at_risk_this_winter_is_the_winter_ranking_with_a_note(make_ask_client):
    client, _, _ = make_ask_client([
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "window": "snow_season", "year": 2026})]),
        ScriptedTurn(text="Alpha ranks first in the winter ranking."),
    ])
    a = ask(client, "Which hub is most at risk this winter?")
    assert (a["narrative_reason"], a["narrative_basis"]) == ("model", "model") and not a["refused"]
    assert a["query"]["tool"] == "rank_hubs" and a["query"]["group"] == "winter" and a["query"]["window"] == "history"
    assert a["results"][0]["kind"] == "ranking" and a["follow_ups"]
    assert len(a["notices"]) == 1 and a["notices"][0] in a["narrative"]


def test_d63_the_prompt_maps_named_times_and_keeps_forecast_for_predictions(config):
    text = " ".join(build_instructions(config).split())
    assert '"this winter" is snow_season 2026' in text and '"next winter" is snow_season 2027' in text
    assert '"this year" and "right now" are calendar_year 2026' in text
    assert "Such a question is not a forecast" in text
    assert "A request to predict future weather" in text
    assert "Questions about future weather (next winter" not in text


# --------------------------------------------------------------------------- D64 forecast evidence


@pytest.mark.parametrize(
    "offer, kind, tool",
    [
        (HUBS, "ranking", "rank_hubs"),  # every hub named: the ranking, not 8 lookups
        ([], "ranking", "rank_hubs"),
        (["alpha", "bravo"], "comparison", "compare_hubs"),
        (["alpha"], "figures", "get_hub_figures"),
    ],
)
def test_d64_forecast_evidence_is_one_main_history_result(make_ask_client, offer, kind, tool):
    client, _, _ = make_ask_client(
        [ScriptedTurn(tool_calls=[("decline", {"reason": "forecast", "offer_evidence": offer, "hazards": ["snow"]})])]
    )
    a = ask(client, "Will it snow more next winter?")
    assert a["refused"] and a["evidence_attached"] and (a["narrative_reason"], a["narrative_basis"]) == ("refused", "results")
    assert [r["kind"] for r in a["results"]] == [kind] and a["query"]["tool"] == tool
    assert a["follow_ups"]
    if kind == "ranking":
        assert a["query"]["group"] == "snow"


def test_d64_investment_naming_every_hub_gets_the_ranking(make_ask_client):
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("decline", {"reason": "investment", "offer_evidence": HUBS})])])
    a = ask(client, "Which hub should we close?")
    assert [r["kind"] for r in a["results"]] == ["ranking"] and a["query"]["group"] == "all" and a["follow_ups"]


# --------------------------------------------------------------------------- D64 every path


def _rendered_kinds() -> set[str]:
    return set(re.findall(r'res\.kind === "(\w+)"', APP_JS.read_text()))


CALLS = {
    "ranking": ("rank_hubs", {"group": "winter"}),
    "explanation": ("explain_ranking", {"hub_id": "alpha", "group": "winter"}),
    "figures": ("get_hub_figures", {"hub_id": "alpha", "measures": ["snow_days"]}),
    "comparison": ("compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["snow"]}),
    "damage": ("get_reported_damage", {"hub_ids": ["alpha"]}),
}


def _turns(pair, call):
    if pair == ("model", "model"):
        return [ScriptedTurn(tool_calls=[call]), ScriptedTurn(text="Here is what was recorded.")]
    if pair == ("guard_replaced", "results"):
        return [ScriptedTurn(tool_calls=[call]), ScriptedTurn(text="Alpha had 999 snow days.")]
    if pair == ("provider_failed", "results"):
        return [ScriptedTurn(tool_calls=[call]), ProviderError("error", "HTTP 400")]
    if pair == ("refused", "results"):  # a mixed question: the answerable part, and a decline
        return [ScriptedTurn(tool_calls=[call, ("decline", {"reason": "off_topic"})])]
    raise AssertionError(f"no script for {pair}")


RESULT_PAIRS = [(r, b) for r, bases in ALLOWED_PAIRS.items() for b in bases if b in ("model", "results")]


def test_d64_the_paths_with_results_are_the_four_known_ones():
    assert sorted(RESULT_PAIRS) == sorted(
        [("model", "model"), ("guard_replaced", "results"), ("provider_failed", "results"), ("refused", "results")]
    )


@pytest.mark.parametrize("pair", RESULT_PAIRS)
@pytest.mark.parametrize("kind", list(CALLS))
def test_d64_every_answer_with_results_has_a_main_query_cards_and_follow_ups(make_ask_client, pair, kind):
    client, _, _ = make_ask_client(_turns(pair, CALLS[kind]))
    a = ask(client, "A question")
    assert (a["narrative_reason"], a["narrative_basis"]) == pair
    assert a["query"] is not None and a["query"]["tool"] == CALLS[kind][0]
    assert a["results"] and {r["kind"] for r in a["results"]} <= _rendered_kinds()
    assert a["follow_ups"], (pair, kind)


def test_d64_the_page_renders_every_result_kind_as_a_card():
    assert set(RESULT_KINDS) <= _rendered_kinds()


def test_d64_a_change_report_also_has_follow_ups(config):
    data = {"query": {"hub": None}, "hubs": []}
    assert followups.from_results(config, [{"kind": "changes", "data": data}]) == [followups.OVERALL]


def test_d63_the_history_note_and_a_denial_pass_the_scope_check_and_a_forecast_does_not(config, snapshot):
    from northline.assistant.guard import scope_check

    note = dispatch(config, snapshot, "rank_hubs", {"group": "all", "window": "calendar_year", "year": 2026}).notes[0]
    assert scope_check(note) == "passed"
    assert scope_check("Alpha is first; this is history, not a forecast.") == "passed"
    assert scope_check("This is not an investment verdict.") == "passed"
    for text in ("The forecast for Alpha is bad.", "Alpha will get more snow.", "Next winter looks worse.", "Invest in Alpha."):
        assert scope_check(text).startswith("failed"), text


def test_d63_the_prompt_says_shown_notes_are_not_repeated(config):
    assert "notes_shown_to_user are printed under your answer word for word" in " ".join(build_instructions(config).split())
