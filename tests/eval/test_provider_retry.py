"""One retry on a provider timeout (D45): logged in the audit record and counted by the live eval."""

import json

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


def test_other_provider_errors_are_not_retried(make_ask_client):
    client, provider, audit = make_ask_client([ProviderError("error", "HTTP 500"), RANK, TEXT])
    a = ask(client)
    assert a["narrative"] == template.NO_RESULT_ANSWER and len(provider.requests) == 1
    assert audit_line(audit)["provider_retries"] == []


def test_the_live_eval_counts_retries(config, snapshots_root):
    case = {"id": "c", "category": "wording", "steps": [{"question": "q", "tool": "rank_hubs"}]}
    provider = ScriptedProvider([ProviderError("timeout", "APITimeoutError"), RANK, TEXT])
    runs = live_eval.run_eval(config, snapshots_root / SNAPSHOT_ID, lambda: provider, [case], None, workers=1, progress=lambda s: None)
    assert runs[0].ok and runs[0].steps[0].provider_retries == ["timeout: APITimeoutError"]
    tot = live_eval.totals(runs, [])
    assert tot["provider_retries"] == 1 and tot["questions_retried"] == 1 and tot["provider_errors"] == 0
