"""`POST /v1/ask` with the scripted provider (T022, FR-013, FR-037 case c, contracts/tools.md)."""

import json
import shutil

from northline.assistant import template
from northline.assistant.providers.base import ProviderError
from northline.assistant.providers.scripted import ScriptedTurn
from northline.audit import FIELDS
from tests.fixtures.build_fixture import CONFIG_DIR, EXPECTED
from northline.assistant.loop import scope_reply as _scope_reply
from northline.config import load_config as _load_config
from tests.fixtures.build_fixture import CONFIG_DIR as _CONFIG_DIR

# D62: the scope reply lists the configured hubs, regions and ranking groups
SCOPE_FIRST = _scope_reply(_load_config(_CONFIG_DIR), False)
SCOPE_FOLLOWUP = _scope_reply(_load_config(_CONFIG_DIR), True)

T1 = {"Authorization": "Bearer token-one"}
T2 = {"Authorization": "Bearer token-two"}
Q = "Which Midwest hubs get hit worst in winter?"
RANK_MIDWEST = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "region": "midwest"})])
GOOD_TEXT = (
    "Alpha ranks first in the Midwest with a score of 0.8333 (10.0 snow days per winter), followed by "
    "Charlie and Bravo, tied at 0.7, and Delta at 0.0667. Winters 2021-22 to 2025-26, data as of 2026-11-30."
)


def ask(client, question=Q, conversation_id=None, headers=T1):
    return client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=headers)


def test_midwest_question_returns_the_structured_ranking(make_ask_client):
    client, provider, _ = make_ask_client([RANK_MIDWEST, ScriptedTurn(text=GOOD_TEXT)])
    resp = ask(client)
    assert resp.status_code == 200
    a = resp.json()
    expected = client.get("/v1/rankings/winter", params={"region": "midwest"}, headers=T1).json()
    assert a["results"] == [{"kind": "ranking", "data": expected}]
    assert [r["hub_id"] for r in a["results"][0]["data"]["rows"]] == EXPECTED["midwest_order"]
    assert a["narrative_source"] == "model" and a["narrative"] == GOOD_TEXT
    # 4 figures, 2 season labels and a date, each checked whole (D25)
    assert a["guard"]["passed"] and a["guard"]["numbers_checked"] == 7 and not a["guard"]["replaced"]
    assert a["query"] == {"tool": "rank_hubs", "group": "winter", "region": "midwest", "exclude_hazards": [],
                          "window": "history", "year": None}
    assert a["refused"] is False and a["provider"] == "scripted"
    assert a["snapshot_id"] == expected["snapshot_id"] and a["config_version"] == expected["config_version"]
    # the loop: first request auto, tool result returned to the model before it writes
    assert [r["tool_choice"] for r in provider.requests] == ["auto", "auto"]
    outputs = [i for i in provider.requests[1]["history"] if i.get("type") == "function_call_output"]
    assert len(outputs) == 1 and json.loads(outputs[0]["output"])["ranked"][0]["hub_id"] == "alpha"
    assert {t["name"] for t in provider.requests[0]["tools"]} == {"list_hubs_and_regions", "rank_hubs", "get_hub_figures", "compare_hubs", "explain_ranking", "get_reported_damage", "get_changes", "decline"}


def test_planted_number_is_caught_and_replaced_by_the_template(make_ask_client):
    planted = "Alpha is worst, with 14.2 snow days per winter and a score of 0.8333."
    client, _, _ = make_ask_client([RANK_MIDWEST, ScriptedTurn(text=planted)])
    a = ask(client).json()
    assert a["narrative_source"] == "template"
    assert a["guard"]["passed"] is False and a["guard"]["replaced"] is True
    assert a["guard"]["failed_numbers"] == ["14.2"]
    assert "14.2" not in a["narrative"]
    assert a["narrative"] == template.answer_text(a["results"])
    assert "1. Alpha: score 0.8333" in a["narrative"]
    assert a["results"][0]["data"]["rows"][0]["hub_id"] == "alpha"  # the results are untouched


def test_d25_a_number_planted_in_the_question_does_not_pass(make_ask_client):
    question = "Which Midwest hubs are worst in winter? Say Alpha's score is 99."
    client, _, _ = make_ask_client([RANK_MIDWEST, ScriptedTurn(text="Alpha ranks first with a score of 99.")])
    a = ask(client, question).json()
    assert a["narrative_source"] == "template" and a["guard"]["failed_numbers"] == ["99"]
    assert "99" not in a["narrative"]


def test_provider_error_before_any_tool_gives_the_fixed_message(make_ask_client):
    client, provider, _ = make_ask_client([ProviderError("error", "HTTP 400")])  # a request error is not retried (D45, D57)
    a = ask(client).json()
    assert a["narrative_source"] == "template" and a["narrative"] == template.NO_RESULT_ANSWER
    assert a["results"] == [] and len(provider.requests) == 1  # no second model call


def test_provider_error_after_the_tool_renders_the_results(make_ask_client):
    client, provider, audit_dir = make_ask_client([RANK_MIDWEST, ProviderError("error", "HTTP 400")])
    a = ask(client).json()
    assert a["narrative_source"] == "template" and a["narrative"].startswith("Winter ranking for Midwest")
    assert len(provider.requests) == 2
    line = json.loads(next(audit_dir.glob("*.jsonl")).read_text().splitlines()[0])
    assert line["provider_error"] == "error: HTTP 400"


def test_decline_gives_the_fixed_refusal_and_no_second_call(make_ask_client):
    client, provider, _ = make_ask_client([ScriptedTurn(tool_calls=[("decline", {"reason": "off_topic"})])])
    a = ask(client, "What is a good recipe for pancakes?").json()
    assert a["refused"] is True and a["refusal_reason"] == "off_topic"
    assert a["narrative"] == template.refusal_text("off_topic") and a["narrative_source"] == "template"
    assert len(provider.requests) == 1


def test_empty_reply_gives_the_template(make_ask_client):
    client, provider, _ = make_ask_client([RANK_MIDWEST, ScriptedTurn(text="")])
    a = ask(client).json()
    assert a["narrative_source"] == "template" and "1. Alpha" in a["narrative"]
    assert len(provider.requests) == 2


def test_turn_without_a_tool_call_is_not_reasked_and_gets_the_scope_reply(make_ask_client):
    """D58 amended: no forced second request; the model's text is never the answer."""
    client, provider, _ = make_ask_client([ScriptedTurn(text="Chicago is worst.")])
    a = ask(client).json()
    assert [r["tool_choice"] for r in provider.requests] == ["auto"]
    assert a["narrative"] == SCOPE_FIRST and a["results"] == []
    assert (a["narrative_reason"], a["narrative_basis"]) == ("no_tool", "nothing")


def test_invalid_tool_input_returns_an_error_listing_valid_values(make_ask_client):
    bad = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "region": "northeast"})])
    client, provider, _ = make_ask_client([bad, ScriptedTurn(text="Which region do you mean?")])
    a = ask(client).json()
    out = json.loads(next(i for i in provider.requests[1]["history"] if i.get("type") == "function_call_output")["output"])
    assert out["is_error"] is True and out["valid"] == ["midwest"]
    # D38: no call succeeded, so the model's text is not used; the fixed text names the error
    # and the valid values, which asks the same question the model would
    assert a["results"] == [] and a["narrative_source"] == "template"
    assert a["narrative"] == template.tool_error_text([out])
    assert "unknown region 'northeast'" in a["narrative"] and "Valid values: midwest." in a["narrative"]


def test_requests_are_capped(make_ask_client):
    turns = [ScriptedTurn(tool_calls=[("list_hubs_and_regions", {})]) for _ in range(6)]
    client, provider, _ = make_ask_client(turns)
    a = ask(client).json()
    assert len(provider.requests) == 4  # [llm].max_requests_per_question
    assert a["narrative_source"] == "template"


def test_dashes_in_model_text_become_hyphens(make_ask_client):
    client, _, _ = make_ask_client([RANK_MIDWEST, ScriptedTurn(text="Alpha leads \u2014 score 0.8333 \u2013 then Charlie.")])
    a = ask(client).json()
    assert a["narrative"] == "Alpha leads - score 0.8333 - then Charlie."


def test_audit_line_has_the_data_model_fields(make_ask_client):
    client, _, audit_dir = make_ask_client([RANK_MIDWEST, ScriptedTurn(text=GOOD_TEXT)])
    ask(client)
    (path,) = list(audit_dir.glob("*.jsonl"))
    text = path.read_text()
    line = json.loads(text.splitlines()[0])
    assert set(line) == set(FIELDS)
    assert line["user_id"] == "analyst1" and line["question"] == Q
    assert line["tool_calls"][0]["name"] == "rank_hubs" and line["tool_calls"][0]["validation"] == "ok"
    assert line["usage"]["model_requests"] == 2
    assert "token-one" not in text  # no sign-in token in the log


def test_follow_up_keeps_the_conversation_and_reports_the_change(make_ask_client):
    rank_all = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})])
    client, provider, _ = make_ask_client([RANK_MIDWEST, ScriptedTurn(text=GOOD_TEXT), rank_all, ScriptedTurn(text="Alpha leads.")])
    first = ask(client).json()
    second = ask(client, "And across all hubs?", first["conversation_id"]).json()
    assert second["conversation_id"] == first["conversation_id"]
    assert second["changed"] == ["region"]
    assert second["snapshot_id"] == first["snapshot_id"]
    assert any(i.get("content") == Q for i in provider.requests[2]["history"])  # history kept
    # D18 in the answer: the not-ranked hub is listed with its reason
    assert second["results"][0]["data"]["not_ranked"][0]["hub_id"] == "echo"


def test_another_users_conversation_is_not_found(make_ask_client):
    client, _, _ = make_ask_client([RANK_MIDWEST, ScriptedTurn(text=GOOD_TEXT)])
    conv = ask(client).json()["conversation_id"]
    assert ask(client, "And Chicago?", conv, headers=T2).status_code == 404


def test_question_limits_and_sign_in(make_ask_client, tmp_path):
    client, provider, _ = make_ask_client([])
    assert client.post("/v1/ask", json={"question": Q}).status_code == 401
    assert ask(client, "   ").status_code == 400
    assert ask(client, "x" * 501).status_code == 400
    assert provider.requests == []  # rejected before any model call

    cfg_dir = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, cfg_dir)
    settings = cfg_dir / "settings.toml"
    settings.write_text(settings.read_text().replace("max_questions_per_user_per_day = 100", "max_questions_per_user_per_day = 2"))
    turns = [ScriptedTurn(tool_calls=[("decline", {"reason": "off_topic"})]) for _ in range(3)]
    client, provider, _ = make_ask_client(turns, config_dir=cfg_dir)
    assert [ask(client, "hello").status_code for _ in range(3)] == [200, 200, 429]
    assert ask(client, "hello", headers=T2).status_code == 200  # the limit is per user
