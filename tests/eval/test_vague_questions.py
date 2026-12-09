"""D58: a question with nothing to look up ("?", "...") gets the fixed scope reply. The model is
not called, the conversation's history and previous main query are untouched (D34), so the next
real follow-up still changes the previous answer. Only content-free text (no letter or digit in
any script) is caught here (amended 2026-12-09: the filler-word list is gone); everything else,
including any question in Hebrew or another non-Latin script, goes to the model, and a question
it looks nothing up for gets the same reply (tests/eval/test_no_tool_reply.py)."""

import json

import pytest

from northline.assistant import guard, template
from northline.assistant.providers.scripted import ScriptedTurn
from northline.assistant.loop import scope_reply as _scope_reply
from northline.config import load_config as _load_config
from tests.fixtures.build_fixture import CONFIG_DIR as _CONFIG_DIR

# D62: the scope reply lists the configured hubs, regions and ranking groups
SCOPE_FIRST = _scope_reply(_load_config(_CONFIG_DIR), False)
SCOPE_FOLLOWUP = _scope_reply(_load_config(_CONFIG_DIR), True)

T1 = {"Authorization": "Bearer token-one"}
RANK_ALL = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all"})])
RANK_NO_HEAT = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all", "exclude_hazards": ["heat"]})])
TEXT = ScriptedTurn(text="Here is the ranking.")


@pytest.mark.parametrize(
    "question",
    ["?", "??", "...", " ? ", "!?", "-", "\U0001f914"],
)
def test_d58_content_free_questions_are_vague(question):
    assert guard.is_vague(question)


@pytest.mark.parametrize(
    "question",
    [
        "ok, and without heat?", "without heat?", "Denver?", "more about Denver", "what about Miami?", "2025?",
        "hmm, Denver?", "why?", "Chicago", "again", "and without snow?", "hmm", "ok", "more", "what?",
        "מה?",  # Hebrew "what?"
        "ומה בלי חום?",  # Hebrew "and without heat?"
        "עוד",  # Hebrew "more"
        "Ещё?",  # Russian "more?"
        "更多",  # Chinese "more"
        "ماذا؟",  # Arabic "what?" with the Arabic question mark
    ],
)
def test_d58_real_questions_and_non_latin_text_are_never_vague(question):
    assert not guard.is_vague(question)


def ask(client, question, conversation_id=None):
    resp = client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_d58_a_vague_question_gets_the_fixed_reply_without_the_model(make_ask_client):
    client, provider, audit = make_ask_client([RANK_ALL, TEXT, RANK_NO_HEAT, TEXT])
    first = ask(client, "Which hubs carry the most weather risk overall?")
    cid = first["conversation_id"]
    requests_before = len(provider.requests)
    for q in ("?", "..."):
        a = ask(client, q, cid)
        assert a["narrative"] == SCOPE_FOLLOWUP and a["narrative_source"] == "template"
        assert a["narrative_reason"] == "vague_question"
        assert a["results"] == [] and a["query"] is None and a["changed"] == [] and not a["refused"]
        assert "suggestions" not in a  # Ask next is the page's one rule (D59), not an API field
    assert len(provider.requests) == requests_before  # the model was not asked
    # the next real follow-up still starts from the ranking before "?" (D34)
    after = ask(client, "without heat?", cid)
    assert after["query"]["exclude_hazards"] == ["heat"] and after["changed"] == ["exclude_hazards"]
    # the vague questions are not in the history the model sees
    users = [m["content"] for m in provider.requests[-1]["history"] if m.get("role") == "user"]
    assert users == ["Which hubs carry the most weather risk overall?", "without heat?"]
    lines = [json.loads(x) for x in next(audit.glob("*.jsonl")).read_text().splitlines()]
    vague = [x for x in lines if x["question"] in ("?", "...")]
    assert len(vague) == 2 and all(x["usage"]["model_requests"] == 0 and x["tool_calls"] == [] for x in vague)


def test_d58_the_reply_mentions_the_last_answer_only_when_there_is_one(make_ask_client):
    client, _, _ = make_ask_client([])
    a = ask(client, "?")  # the first question of a conversation
    assert a["narrative"] == SCOPE_FIRST and "last answer" not in a["narrative"]
    assert "last answer" in template.SCOPE_REPLY_FOLLOWUP


def test_d58_the_reply_has_no_numbers_and_plain_hyphens():
    for text in (template.SCOPE_REPLY_FIRST, template.SCOPE_REPLY_FOLLOWUP):
        assert not any(ch.isdigit() for ch in text)
        assert "\u2013" not in text and "\u2014" not in text
