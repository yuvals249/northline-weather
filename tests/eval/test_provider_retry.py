"""One retry on a provider timeout (D45; since D57 also a lost connection, 429 or 5xx): logged in
the audit record and counted by the live eval."""

import json
from pathlib import Path

import pytest

from northline import live_eval
from northline.assistant import template
from northline.assistant.providers.base import ProviderError
from northline.assistant.providers.scripted import ScriptedProvider, ScriptedTurn
from tests.fixtures.build_fixture import SNAPSHOT_ID

T1 = {"Authorization": "Bearer token-one"}
RANK = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})])
TEXT = ScriptedTurn(text="Alpha ranks first.")


def ask(client):
    resp = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def audit_line(audit_dir):
    return json.loads(next(audit_dir.glob("*.jsonl")).read_text().splitlines()[-1])


def test_one_timeout_is_retried_and_the_answer_is_normal(make_ask_client):
    client, provider, audit = make_ask_client([ProviderError("timeout", "APITimeoutError"), RANK, TEXT])
    a = ask(client)
    assert a["narrative"] == "Alpha ranks first." and a["narrative_source"] == "model"
    assert len(provider.requests) == 3  # the failed request, its retry, the text turn
    assert provider.requests[0] == provider.requests[1]  # the same request again
    line = audit_line(audit)
    assert line["provider_retries"] == ["timeout: APITimeoutError"] and line["provider_error"] is None


def test_a_timeout_after_the_tool_ran_is_also_retried(make_ask_client):
    client, provider, audit = make_ask_client([RANK, ProviderError("timeout", "APITimeoutError"), TEXT])
    a = ask(client)
    assert a["narrative"] == "Alpha ranks first."
    assert audit_line(audit)["provider_retries"] == ["timeout: APITimeoutError"]


def test_only_one_retry_per_question(make_ask_client):
    client, provider, audit = make_ask_client([ProviderError("timeout", "a"), ProviderError("timeout", "b")])
    a = ask(client)
    assert a["narrative"] == template.NO_RESULT_ANSWER and len(provider.requests) == 2
    line = audit_line(audit)
    assert line["provider_retries"] == ["timeout: a"] and line["provider_error"] == "timeout: b"


@pytest.mark.parametrize(
    "error",
    [ProviderError("error", "HTTP 400", retryable=False), ProviderError("refusal", "HTTP 403 permission-denied (xAI content policy)")],
    ids=["request-error-4xx", "policy-refusal-403"],
)
def test_request_errors_and_policy_refusals_are_not_retried(make_ask_client, error):
    """D57 keeps these one-shot: the same request would fail the same way."""
    client, provider, audit = make_ask_client([error, RANK, TEXT])
    a = ask(client)
    assert len(provider.requests) == 1 and a["narrative_source"] == "template"
    assert audit_line(audit)["provider_retries"] == []


@pytest.mark.parametrize("detail", ["HTTP 429", "HTTP 500", "HTTP 503", "APIConnectionError"])
def test_d57_rate_limit_server_and_connection_errors_are_retried_once_and_recorded(make_ask_client, detail):
    """D57 extends the D45 retry: a 429, a 5xx or a lost connection may pass on the same request."""
    client, provider, audit = make_ask_client([ProviderError("error", detail, retryable=True), RANK, TEXT])
    a = ask(client)
    assert a["narrative_source"] == "model" and len(provider.requests) == 3
    line = audit_line(audit)
    assert line["provider_retries"] == [f"error: {detail}"] and line["provider_error"] is None


def test_d57_still_one_retry_per_question_across_kinds(make_ask_client):
    client, provider, audit = make_ask_client(
        [ProviderError("error", "HTTP 503", retryable=True), ProviderError("timeout", "APITimeoutError"), RANK, TEXT]
    )
    a = ask(client)
    assert a["narrative"] == template.NO_RESULT_ANSWER and len(provider.requests) == 2
    line = audit_line(audit)
    assert line["provider_retries"] == ["error: HTTP 503"] and line["provider_error"] == "timeout: APITimeoutError"


def test_the_live_eval_counts_retries(config, snapshots_root):
    case = {"id": "c", "category": "wording", "steps": [{"question": "q", "tool": "rank_hubs"}]}
    provider = ScriptedProvider([ProviderError("timeout", "APITimeoutError"), RANK, TEXT])
    runs = live_eval.run_eval(config, snapshots_root / SNAPSHOT_ID, lambda: provider, [case], None, workers=1, progress=lambda s: None)
    assert runs[0].ok and runs[0].steps[0].provider_retries == ["timeout: APITimeoutError"]
    tot = live_eval.totals(runs, [])
    assert tot["provider_retries"] == 1 and tot["questions_retried"] == 1 and tot["provider_errors"] == 0


def test_d57_the_results_file_labels_every_retry_kind(config, snapshots_root, snapshot, tmp_path):
    """The summary line counted only "timeouts retried" (D45); since D57 a retry can also follow a
    lost connection, 429 or 5xx, so the label names them all."""
    case = {"id": "c", "category": "wording", "steps": [{"question": "q", "tool": "rank_hubs"}]}
    provider = ScriptedProvider([ProviderError("error", "HTTP 503", retryable=True), RANK, TEXT])
    runs = live_eval.run_eval(config, snapshots_root / SNAPSHOT_ID, lambda: provider, [case], None, workers=1, progress=lambda s: None)
    meta = live_eval.run_meta(config, snapshot, "scripted-model", Path("evals/live/questions.toml"), 1, None, "abc1234")
    meta["finished_utc"] = meta["started_utc"]
    md, _ = live_eval.write_results(tmp_path, "scripted-model", meta, [case], runs, [])
    summary, details = md.read_text().split("## Questions and answers")
    assert "timeouts retried" not in summary
    assert "provider retries 1 (D45, D57: timeout, lost connection, 429 or 5xx)" in summary
    assert "Retried after: error: HTTP 503 (D45, D57)" in details
