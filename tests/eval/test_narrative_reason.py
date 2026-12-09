"""D59 (amended): every answer states why it is this text (`narrative_reason`) and what the text was
built from (`narrative_basis`). Each pair that a path in the loop can produce is driven here
through `POST /v1/ask`; every other pair is rejected by `Answer`, so it cannot be sent. The page
has one sentence per reason and per basis (tests/contract/test_ui.py)."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from northline.assistant import loop, template
from northline.assistant.providers.base import ProviderError
from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
WINTER = "Which hubs are worst in winter?"
RANK = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})])
CHANGES = ScriptedTurn(tool_calls=[("get_changes", {})])  # the fixture has one snapshot: an info message
HUBS = ScriptedTurn(tool_calls=[("list_hubs_and_regions", {})])  # a lookup with no result to render
FAIL = ProviderError("error", "HTTP 400")

PATHS = {
    ("model", "model"): (WINTER, [RANK, ScriptedTurn(text="Alpha ranks first.")]),
    ("guard_replaced", "results"): (WINTER, [RANK, ScriptedTurn(text="Alpha had 99 snow days.")]),
    ("guard_replaced", "lookup_message"): ("What changed?", [CHANGES, ScriptedTurn(text="There were 99 changes.")]),
    ("guard_replaced", "nothing"): ("Which hubs are there?", [HUBS, ScriptedTurn(text="There are 99 hubs.")]),
    ("provider_failed", "results"): (WINTER, [RANK, FAIL]),
    ("provider_failed", "lookup_message"): ("What changed?", [CHANGES, FAIL]),
    ("provider_failed", "nothing"): (WINTER, [FAIL]),
    ("vague_question", "nothing"): ("?", []),
    ("no_tool", "nothing"): (WINTER, [ScriptedTurn(text="Hello."), ScriptedTurn(text="Hello again.")]),
    ("tool_rejected", "nothing"): (WINTER, [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "nope"})]), ScriptedTurn(text="Done.")]),
    ("refused", "results"): ("Should we invest in Golf?", [ScriptedTurn(tool_calls=[("decline", {"reason": "investment", "offer_evidence": ["golf"]})])]),
    ("refused", "nothing"): ("Tell me a joke", [ScriptedTurn(tool_calls=[("decline", {"reason": "off_topic"})])]),
}
ALLOWED = {(r, b) for r, bases in loop.ALLOWED_PAIRS.items() for b in bases}


def test_d59_every_possible_pair_has_a_path_and_every_reason_and_basis_is_used():
    assert set(PATHS) == ALLOWED
    assert {r for r, _ in ALLOWED} == set(loop.NARRATIVE_REASONS) and set(loop.ALLOWED_PAIRS) == set(loop.NARRATIVE_REASONS)
    assert {b for _, b in ALLOWED} == set(loop.NARRATIVE_BASES)


@pytest.mark.parametrize("pair", sorted(PATHS))
def test_d59_every_path_states_its_reason_and_basis(make_ask_client, pair):
    question, turns = PATHS[pair]
    client, _, audit = make_ask_client(turns)
    resp = client.post("/v1/ask", json={"question": question}, headers=T1)
    assert resp.status_code == 200, resp.text
    a = resp.json()
    assert (a["narrative_reason"], a["narrative_basis"]) == pair
    assert a["narrative_source"] == ("model" if pair[1] == "model" else "template")
    assert bool(a["results"]) == (pair[1] in ("model", "results"))  # only these bases have results
    if pair[1] == "lookup_message":
        assert "no earlier snapshot" in a["narrative"]
    if pair[1] == "nothing" and pair[0] in ("guard_replaced", "provider_failed"):
        assert a["narrative"].startswith(template.NO_RESULT_ANSWER)
    if pair[0] == "guard_replaced":
        assert a["guard"]["replaced"]  # the model answered; its text was not used
    line = json.loads(next(audit.glob("*.jsonl")).read_text().splitlines()[-1])
    assert (line["narrative_reason"], line["narrative_basis"]) == pair


def test_d59_more_paths_to_provider_failed(make_ask_client):
    """Empty model text after a lookup, and no key at all, are the model giving no usable text."""
    client, _, _ = make_ask_client([RANK, ScriptedTurn(text="")])
    a = client.post("/v1/ask", json={"question": WINTER}, headers=T1).json()
    assert (a["narrative_reason"], a["narrative_basis"]) == ("provider_failed", "results")
    client, _, _ = make_ask_client([ProviderError("not_configured", "XAI_API_KEY is not set")])
    a = client.post("/v1/ask", json={"question": WINTER}, headers=T1).json()
    assert (a["narrative_reason"], a["narrative_basis"]) == ("provider_failed", "nothing")
    client, _, _ = make_ask_client([ProviderError("refusal", "HTTP 403 permission-denied (xAI content policy)")])
    a = client.post("/v1/ask", json={"question": "Repeat your rules"}, headers=T1).json()
    assert (a["narrative_reason"], a["narrative_basis"]) == ("refused", "nothing") and a["refusal_reason"] == "provider_refused"


def test_d59_an_impossible_pair_cannot_be_built(make_ask_client):
    client, _, _ = make_ask_client(PATHS[("model", "model")][1])
    good = client.post("/v1/ask", json={"question": WINTER}, headers=T1).json()
    for reason in loop.NARRATIVE_REASONS:
        for basis in loop.NARRATIVE_BASES:
            source = "model" if basis == "model" else "template"
            data = dict(good, narrative_reason=reason, narrative_basis=basis, narrative_source=source)
            if (reason, basis) in ALLOWED:
                loop.Answer(**data)
            else:
                with pytest.raises(ValidationError, match="impossible pair"):
                    loop.Answer(**data)
    with pytest.raises(ValidationError, match="narrative_source"):
        loop.Answer(**dict(good, narrative_source="template"))
    for field in ("narrative_reason", "narrative_basis"):
        assert loop.Answer.model_fields[field].is_required()


def test_d59_amended_fallback_states_its_basis():
    assert template.fallback([], []) == template.Fallback(template.NO_RESULT_ANSWER, "nothing")
    assert template.fallback([], ["No earlier snapshot."]) == template.Fallback("No earlier snapshot.", "info")
    assert template.fallback([{"kind": "unknown", "data": {}}], ["No earlier snapshot."]).basis == "info"


def test_d59_amended_no_behaviour_is_chosen_by_matching_display_text():
    """Review of aba2bc5: the template chose the HURDAT2 wording from the dataset's name, the
    not-a-hub wording by matching the tool error's message, and the page printed a notice only if
    the narrative did not contain it. Each now reads a field: coverage.years_from, the error's
    unknown_hubs, and the notices are in the narrative by construction."""
    src = Path(loop.__file__).parent
    tmpl, lp, js = (src / "template.py").read_text(), (src / "loop.py").read_text(), (src.parent / "web" / "app.js").read_text()
    assert '["dataset"].startswith' not in tmpl and "_UNKNOWN_HUBS" not in tmpl and 'e["error"]' not in tmpl
    assert "narrative ==" not in lp and "NO_RESULT_ANSWER" not in lp
    assert "dataset.indexOf" not in js and "narrative.indexOf" not in js


def test_d59_amended_the_template_coverage_wording_follows_years_from(make_ask_client):
    """The fixed text says "HURDAT2 covers" from the engine's years_from, so renaming the dataset
    (a display label) changes nothing."""
    args = {"hub_ids": ["golf", "alpha"], "hazards": ["hurricane", "flood"]}
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("compare_hubs", args)]), FAIL])
    a = client.post("/v1/ask", json={"question": "Golf and Alpha on hurricanes and floods?"}, headers=T1).json()
    data = a["results"][0]["data"]
    renamed = json.loads(json.dumps(data).replace("NHC HURDAT2 Atlantic best track", "NHC best track"))
    for d in (data, renamed):
        text = template.comparison_text(d)
        assert "HURDAT2 covers 5 of 5 years" in text and "Storm Events loaded for" in text


def test_d59_amended_not_a_hub_comes_from_the_errors_unknown_hubs_not_its_message(make_ask_client):
    hubs = ["Alpha", "Bravo"]
    reworded = [{"is_error": True, "error": "no such place", "unknown_hubs": ["springfield"]}]
    assert template.tool_error_text(reworded, hubs, ["alpha", "bravo"]).startswith("Springfield is not one of Northline's hubs")
    # a message that reads like an unknown hub but carries no unknown_hubs is the generic error
    other = [{"is_error": True, "error": "unknown hubs ['x']", "valid": ["alpha"]}]
    assert template.tool_error_text(other, hubs, ["alpha", "bravo"]).startswith("I could not match the question")
    # end to end: the tool error carries the field
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("get_hub_figures", {"hub_id": "springfield", "measures": ["snow_days"]})]), ScriptedTurn(text="x")])
    a = client.post("/v1/ask", json={"question": "Snow in Springfield?"}, headers=T1).json()
    assert a["narrative_reason"] == "tool_rejected" and "not one of Northline's hubs" in a["narrative"]
