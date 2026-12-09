"""D58: a question with nothing to look up ("?", "hmm", "more") gets a fixed clarifying reply.
The model is not called, the conversation's history and previous main query are untouched
(D34), so the next real follow-up still changes the previous answer. Only content-free text (no
letter or digit in any script) and a short list of single filler words are caught; everything
else, including any question in Hebrew or another non-Latin script, goes to the model."""

import json

import pytest

from northline.assistant import guard, template
from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
RANK_ALL = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all"})])
RANK_NO_HEAT = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all", "exclude_hazards": ["heat"]})])
TEXT = ScriptedTurn(text="Here is the ranking.")


@pytest.mark.parametrize(
    "question",
    ["?", "??", "...", " ? ", "!?", "-", "\U0001f914", "hmm", "Hmm?", "hmmm", "hm", "huh?", "ok", "OK.",
     "okay", "more", "More?", "what?", "WHAT", "and?", "so?"],
)
def test_d58_content_free_questions_and_single_fillers_are_vague(question):
    assert guard.is_vague(question)


@pytest.mark.parametrize(
    "question",
    [
        "ok, and without heat?", "without heat?", "Denver?", "more about Denver", "what about Miami?", "2025?",
        "hmm, Denver?", "why?", "Chicago", "again", "and without snow?",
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


def test_d58_the_filler_list_is_short_and_ascii():
    assert len(guard.FILLER_WORDS) <= 10 and all(w.isascii() and w.isalpha() for w in guard.FILLER_WORDS)


def ask(client, question, conversation_id=None):
    resp = client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_d58_a_vague_question_gets_the_fixed_reply_without_the_model(make_ask_client):
    client, provider, audit = make_ask_client([RANK_ALL, TEXT, RANK_NO_HEAT, TEXT])
    first = ask(client, "Which hubs carry the most weather risk overall?")
    cid = first["conversation_id"]
    requests_before = len(provider.requests)
    for q in ("?", "hmm"):
        a = ask(client, q, cid)
        assert a["narrative"] == template.VAGUE_ANSWER and a["narrative_source"] == "template"
        assert a["results"] == [] and a["query"] is None and a["changed"] == [] and not a["refused"]
        assert a["suggestions"] == list(template.VAGUE_SUGGESTIONS)
    assert len(provider.requests) == requests_before  # the model was not asked
    # the next real follow-up still starts from the ranking before "?" (D34)
    after = ask(client, "without heat?", cid)
    assert after["query"]["exclude_hazards"] == ["heat"] and after["changed"] == ["exclude_hazards"]
    assert first["suggestions"] == [] and after["suggestions"] == []  # only the D58 reply has them
    # the vague questions are not in the history the model sees
    users = [m["content"] for m in provider.requests[-1]["history"] if m.get("role") == "user"]
    assert users == ["Which hubs carry the most weather risk overall?", "without heat?"]
    lines = [json.loads(x) for x in next(audit.glob("*.jsonl")).read_text().splitlines()]
    vague = [x for x in lines if x["question"] in ("?", "hmm")]
    assert len(vague) == 2 and all(x["usage"]["model_requests"] == 0 and x["tool_calls"] == [] for x in vague)


def test_d58_the_reply_has_no_numbers_and_plain_hyphens():
    assert not any(ch.isdigit() for ch in template.VAGUE_ANSWER)
    assert "–" not in template.VAGUE_ANSWER and "—" not in template.VAGUE_ANSWER


def test_d58_the_examples_are_suggestions_said_once_not_also_in_the_text():
    """The page shows the suggestions as "Ask next" buttons; the narrative does not repeat them (D54)."""
    assert template.VAGUE_SUGGESTIONS == ("Which Midwest hubs get hit worst in winter?", "Without heat?", "Only last winter?")
    assert not any(s.lower().rstrip("?") in template.VAGUE_ANSWER.lower() for s in template.VAGUE_SUGGESTIONS)
