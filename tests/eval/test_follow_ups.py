"""D59: one rule decides Ask next for every answer (assistant/followups.py), and a suggestion is
offered only if it would change the answer. A question with nothing to look up (D58) reuses the
previous answer's follow-ups, or the empty page's examples if there are none."""

import pytest

from northline.assistant import followups
from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
TEXT = ScriptedTurn(text="Here is the ranking.")


def rank(make_ask_client, **tool_input):
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("rank_hubs", tool_input)]), TEXT])
    a = client.post("/v1/ask", json={"question": "Rank the hubs"}, headers=T1).json()
    return a, a["results"][0]["data"]["rows"][0]["hub_name"]


@pytest.mark.parametrize(
    ("tool_input", "expected"),
    [
        ({"group": "winter"}, ["Why is {top} first?", "Only last winter?", "Midwest only?"]),
        ({"group": "winter", "region": "midwest", "window": "last_winter"}, ["Why is {top} first?", "All hubs?"]),
        ({"group": "all"}, ["Why is {top} first?", "Without heat?", "Midwest only?"]),
        ({"group": "all", "region": "midwest"}, ["Why is {top} first?", "Without heat?", "All hubs?"]),
        # changes nothing, so never offered: heat already excluded, or heat is the whole ranking
        ({"group": "all", "exclude_hazards": ["heat"]}, ["Why is {top} first?", "Midwest only?"]),
        ({"group": "heat"}, ["Why is {top} first?", "Midwest only?"]),
        ({"group": "hurricane"}, ["Why is {top} first?", "Midwest only?"]),
        # a winter ranking for last winter is already last winter
        ({"group": "winter", "window": "last_winter"}, ["Why is {top} first?", "Midwest only?"]),
    ],
)
def test_d59_follow_ups_fit_the_ranking_and_each_changes_it(make_ask_client, tool_input, expected):
    a, top = rank(make_ask_client, **tool_input)
    assert a["follow_ups"] == [e.format(top=top) for e in expected]


def test_d59_midwest_only_is_not_offered_when_every_hub_in_view_is_midwest(config):
    midwest = next(r for r in config.regions if r.id == "midwest")
    data = {"query": {"hazard_group": "winter", "region": None, "window": "history", "hubs": list(midwest.hubs)},
            "rows": [{"hub_name": "Alpha"}], "parameters_used": {"measures": [{"id": "snow_days", "weight": 1.0}]}}
    assert followups.from_results(config, [{"kind": "ranking", "data": data}]) == ["Why is Alpha first?", "Only last winter?"]
    data["query"]["hubs"] = [h.id for h in config.hubs]
    data["query"]["region"] = "everything"
    assert "All hubs?" not in followups.from_results(config, [{"kind": "ranking", "data": data}])


def test_d64_a_refusal_with_evidence_offers_follow_ups(make_ask_client):
    # D59 offered none for an answer without a ranking; D64: every answer with results has them
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("decline", {"reason": "investment", "offer_evidence": ["golf"]})])])
    a = client.post("/v1/ask", json={"question": "Should we invest in Golf?"}, headers=T1).json()
    assert a["refused"] and a["follow_ups"] == [followups.OVERALL]


def test_d59_a_vague_question_reuses_the_previous_follow_ups_or_the_examples(make_ask_client):
    winter = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), TEXT]
    lookup = [ScriptedTurn(tool_calls=[("decline", {"reason": "off_topic"})])]
    client, provider, _ = make_ask_client([*winter, *lookup])

    def ask(q, cid=None):
        body = {"question": q} | ({"conversation_id": cid} if cid else {})
        return client.post("/v1/ask", json=body, headers=T1).json()

    first = ask("?")  # the first question of a conversation: the empty page's examples
    assert first["follow_ups"] == list(followups.EXAMPLE_QUESTIONS)
    cid = first["conversation_id"]
    ranked = ask("Which hubs are worst in winter?", cid)
    assert ranked["follow_ups"] and ask("?", cid)["follow_ups"] == ranked["follow_ups"]
    assert ask("...", cid)["follow_ups"] == ranked["follow_ups"]  # a vague question changes nothing
    off = ask("Tell me a joke", cid)  # an answer with no follow-ups
    assert off["follow_ups"] == [] and ask("?", cid)["follow_ups"] == list(followups.EXAMPLE_QUESTIONS)
    assert len(provider.requests) == 3  # the vague questions made none
