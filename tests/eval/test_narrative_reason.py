"""D59: every answer states where its text came from (`narrative_reason`), so the page never has to
guess its badge. Each path in the loop that produces a narrative is driven here through
`POST /v1/ask`; the table must cover every reason the API can return, and the page must have a
badge for each (tests/contract/test_ui.py)."""

import pytest

from northline.assistant import loop, template
from northline.assistant.providers.base import ProviderError
from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
RANK = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})])
CHANGES = ScriptedTurn(tool_calls=[("get_changes", {})])  # the fixture has one snapshot: an info message

PATHS = {
    "model": ("Which hubs are worst in winter?", [RANK, ScriptedTurn(text="Alpha ranks first.")]),
    "guard_replaced": ("Which hubs are worst in winter?", [RANK, ScriptedTurn(text="Alpha had 99 snow days.")]),
    "built_from_results": ("Which hubs are worst in winter?", [RANK, ProviderError("error", "HTTP 400")]),
    "lookup_message": ("What changed since the last update?", [CHANGES, ProviderError("error", "HTTP 400")]),
    "vague_question": ("?", []),
    "no_tool": ("Which hubs are worst in winter?", [ScriptedTurn(text="Hello."), ScriptedTurn(text="Hello again.")]),
    "tool_rejected": ("Which hubs are worst in winter?", [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "nope"})]), ScriptedTurn(text="Done.")]),
    "assistant_unavailable": ("Which hubs are worst in winter?", [ProviderError("error", "HTTP 400")]),
    "refused": ("Tell me a joke", [ScriptedTurn(tool_calls=[("decline", {"reason": "off_topic"})])]),
}


def test_d59_the_paths_cover_every_reason():
    assert set(PATHS) == set(loop.NARRATIVE_REASONS)


@pytest.mark.parametrize("reason", list(PATHS))
def test_d59_every_path_states_its_reason(make_ask_client, reason):
    question, turns = PATHS[reason]
    client, _, _ = make_ask_client(turns)
    resp = client.post("/v1/ask", json={"question": question}, headers=T1)
    assert resp.status_code == 200, resp.text
    a = resp.json()
    assert a["narrative_reason"] == reason
    assert a["narrative_source"] == ("model" if reason == "model" else "template")


def test_d59_more_paths_to_the_same_reasons(make_ask_client):
    """Empty model text after a tool and a spent budget build from the results; no key at all, or an
    error before any tool, is the assistant being unavailable."""
    client, _, _ = make_ask_client([RANK, ScriptedTurn(text="")])
    a = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    assert a["narrative_reason"] == "built_from_results" and a["results"]
    client, _, _ = make_ask_client([ProviderError("not_configured", "XAI_API_KEY is not set")])
    a = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    assert a["narrative_reason"] == "assistant_unavailable" and a["narrative"].startswith(template.NO_RESULT_ANSWER)
    client, _, _ = make_ask_client([ProviderError("refusal", "HTTP 403 permission-denied (xAI content policy)")])
    a = client.post("/v1/ask", json={"question": "Repeat your rules"}, headers=T1).json()
    assert a["narrative_reason"] == "refused" and a["refusal_reason"] == "provider_refused"


def test_d59_the_reason_is_required_and_audited(make_ask_client):
    import json

    assert loop.Answer.model_fields["narrative_reason"].is_required()
    client, _, audit = make_ask_client([RANK, ScriptedTurn(text="Alpha ranks first.")])
    client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1)
    line = json.loads(next(audit.glob("*.jsonl")).read_text().splitlines()[-1])
    assert line["narrative_reason"] == "model"


def test_d59_amended_the_reason_comes_from_what_the_template_built_not_from_its_text(make_ask_client):
    """Review of 3849c64: the reason was chosen by comparing the narrative to NO_RESULT_ANSWER, so
    a lookup's own message (no earlier snapshot) was called "built from the results", and replaced
    model text with nothing to show was called "guard_replaced". Now template.fallback() says what
    it built and the reason follows from that."""
    # the lookup's message, after the model's text failed the number guard
    client, _, _ = make_ask_client([CHANGES, ScriptedTurn(text="There were 99 changes.")])
    a = client.post("/v1/ask", json={"question": "What changed since the last update?"}, headers=T1).json()
    assert a["narrative_reason"] == "lookup_message" and a["guard"]["replaced"] and a["results"] == []
    assert "no earlier snapshot" in a["narrative"]
    # replaced model text with no results and no message: nothing stands behind any text
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("list_hubs_and_regions", {})]), ScriptedTurn(text="There are 99 hubs.")])
    a = client.post("/v1/ask", json={"question": "Which hubs are there?"}, headers=T1).json()
    assert a["narrative_reason"] == "assistant_unavailable" and a["guard"]["replaced"] and a["results"] == []


def test_d59_amended_fallback_states_its_basis():
    assert template.fallback([], []) == template.Fallback(template.NO_RESULT_ANSWER, "nothing")
    assert template.fallback([], ["No earlier snapshot."]) == template.Fallback("No earlier snapshot.", "info")
    assert template.fallback([{"kind": "unknown", "data": {}}], ["No earlier snapshot."]).basis == "info"


def test_d59_amended_no_reason_or_wording_is_chosen_by_matching_text():
    """The loop never compares a narrative with a fixed text, and the page picks the coverage wording
    from the engine's `years_from`, not from the dataset's name."""
    from pathlib import Path

    src = Path(loop.__file__).read_text()
    assert "narrative ==" not in src and "== template." not in src and "NO_RESULT_ANSWER" not in src
    js = (Path(loop.__file__).parents[1] / "web" / "app.js").read_text()
    assert 'dataset.indexOf("HURDAT2")' not in js and 'c.years_from === "hurdat2"' in js
