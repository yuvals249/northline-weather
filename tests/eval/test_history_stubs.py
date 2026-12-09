"""D62: the model sees earlier answers only as stubs: the main query's tool and parameters and,
for a ranking, the hub order by name; never figures or its earlier text. With the figures in the
history the model answered follow-ups such as "top 2" from them without calling a tool, so the
user got the scope reply (no_tool) instead of an answer. Also D62: the scope reply lists the
configured hubs, regions and ranking groups, so a question the model looked nothing up for
("what about Phoenix?") still shows what can be asked."""

import json
import re

from northline.assistant.loop import scope_reply
from northline.assistant.providers.scripted import ScriptedTurn
from northline.engine.ranking import groups

T1 = {"Authorization": "Bearer token-one"}
RANK = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})])
TEXT = ScriptedTurn(text="Alpha ranks first, with a score of 0.6667.")
SCORE = re.compile(r"\b0\.\d{3,}\b")


def _ask(client, question, cid=None):
    body = {"question": question} | ({"conversation_id": cid} if cid else {})
    resp = client.post("/v1/ask", json=body, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_d62_the_next_request_carries_a_stub_with_the_order_and_no_figures(make_ask_client):
    client, provider, _ = make_ask_client([RANK, TEXT, RANK, TEXT])
    first = _ask(client, "Which hubs are worst in winter?")
    _ask(client, "top 2", first["conversation_id"])
    history = provider.requests[2]["history"]  # the first request of the second question
    assert history[-1] == {"role": "user", "content": "top 2"}
    earlier = json.dumps(history[:-1])
    assert history[0] == {"role": "user", "content": "Which hubs are worst in winter?"}
    stub = history[1]["content"]
    assert len(history) == 3 and history[1]["role"] == "assistant"
    assert stub.startswith('(answered rank_hubs {"group": "winter"')
    order = [r["hub_name"] for r in first["results"][0]["data"]["rows"]]
    assert "order: " + ", ".join(order) in stub
    assert "figures were shown to the user and are not repeated here" in stub
    assert not SCORE.search(earlier) and "0.6667" not in earlier and "function_call_output" not in earlier


def test_d62_a_refusal_with_evidence_is_a_stub_naming_both(make_ask_client):
    decline = ScriptedTurn(tool_calls=[("decline", {"reason": "forecast", "hazards": ["snow"]})])
    client, provider, _ = make_ask_client([decline, RANK, TEXT])
    first = _ask(client, "Will it snow more next winter?")
    _ask(client, "Without heat?", first["conversation_id"])
    stub = provider.requests[1]["history"][1]["content"]
    assert stub.startswith("(declined: forecast, with history shown instead; answered rank_hubs")
    assert not SCORE.search(stub)


def test_d62_the_scope_reply_lists_every_configured_hub_region_and_group(config, make_ask_client):
    client, _, _ = make_ask_client([ScriptedTurn(text="Phoenix is not a hub.")])
    a = _ask(client, "what about Phoenix?")
    assert a["narrative_reason"] == "no_tool" and a["narrative"] == scope_reply(config, False)
    text = a["narrative"]
    assert all(h.name in text for h in config.hubs) and all(r.name in text for r in config.regions)
    assert all((g if g != "all" else "all hazards").replace("_", " ") in text for g in groups(config))
    assert "Phoenix" not in text and not re.search(r"\d", text)
