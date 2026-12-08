"""Which call is an answer's main query (D30, D34), through `POST /v1/ask` with the scripted provider.

Only calls that return a ranking, explanation, figures, comparison, damage or changes result can be the
main query. `list_hubs_and_regions` (kind meta), `decline` and a call rejected for bad input never
are, wherever they come in the answer; an answer with no result keeps the conversation's previous
main query, so the next follow-up still changes the last real result.
"""

from northline.assistant.loop import RESULT_KINDS
from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
META = ("list_hubs_and_regions", {})
RANK_ALL = ("rank_hubs", {"group": "all"})


def ask(client, question, conversation_id=None):
    resp = client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_only_result_kinds_can_be_main():
    assert RESULT_KINDS == ("ranking", "explanation", "figures", "comparison", "damage", "changes")


def test_meta_before_a_ranking_is_not_the_main_query(make_ask_client):
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[META, RANK_ALL]), ScriptedTurn(text=None)])
    a = ask(client, "Rank every hub on all hazards")
    assert a["query"]["tool"] == "rank_hubs" and [r["kind"] for r in a["results"]] == ["ranking"]


def test_a_meta_only_answer_keeps_the_previous_main_query(make_ask_client):
    turns = [
        ScriptedTurn(tool_calls=[RANK_ALL]), ScriptedTurn(text=None),
        ScriptedTurn(tool_calls=[META]), ScriptedTurn(text="The Midwest hubs are Alpha, Bravo, Charlie and Delta."),
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all", "exclude_hazards": ["heat"]})]), ScriptedTurn(text=None),
    ]
    client, provider, _ = make_ask_client(turns)
    first = ask(client, "Rank every hub on all hazards")
    meta = ask(client, "Which hubs are in the Midwest?", first["conversation_id"])
    assert meta["query"] is None and meta["results"] == [] and meta["changed"] == []
    # the model is still told the all-hazards ranking is the previous main query
    assert '"group": "all"' in provider.requests[2]["instructions"].split("previous_query")[-1]
    follow = ask(client, "ok, and without heat?", first["conversation_id"])
    assert follow["changed"] == ["exclude_hazards"]  # compared with the ranking, not the meta answer
    assert follow["rank_changes"]  # positions compared with the all-hazards ranking two answers back


def test_decline_is_never_the_main_query(make_ask_client):
    """An off-topic refusal has no result. (An investment or forecast refusal gets evidence
    attached by the server, which is a result and becomes the main query, D36; see
    tests/eval/test_guardrails.py.)"""
    turns = [
        ScriptedTurn(tool_calls=[RANK_ALL]), ScriptedTurn(text=None),
        ScriptedTurn(tool_calls=[("decline", {"reason": "off_topic"})]),
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all", "exclude_hazards": ["heat"]})]), ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns)
    first = ask(client, "Rank every hub on all hazards")
    refused = ask(client, "Write me a poem about trucks", first["conversation_id"])
    assert refused["refused"] and refused["query"] is None and refused["results"] == [] and refused["changed"] == []
    follow = ask(client, "ok, and without heat?", first["conversation_id"])
    assert follow["changed"] == ["exclude_hazards"]


def test_decline_with_a_result_in_the_same_turn(make_ask_client):
    """A mixed question: the in-scope result is the main query and the answer is still refused
    (T046 refines the text of mixed answers)."""
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("decline", {"reason": "investment"}), RANK_ALL])])
    a = ask(client, "Rank all hazards and tell us where to invest")
    assert a["refused"] and a["query"]["tool"] == "rank_hubs" and [r["kind"] for r in a["results"]] == ["ranking"]


def test_a_rejected_call_is_never_the_main_query(make_ask_client):
    bad = ("get_hub_figures", {"hub_id": "nowhere", "measures": ["floods"]})
    good = ("get_hub_figures", {"hub_id": "golf", "measures": ["floods"]})
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[bad]), ScriptedTurn(tool_calls=[good]), ScriptedTurn(text=None)])
    a = ask(client, "How often does Golf flood?")
    assert a["query"]["hub_id"] == "golf" and [r["kind"] for r in a["results"]] == ["figures"]
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[bad]), ScriptedTurn(text=None)])
    a = ask(client, "How often does Nowhere flood?")
    assert a["query"] is None and a["results"] == []
