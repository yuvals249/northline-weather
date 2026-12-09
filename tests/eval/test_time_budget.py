"""D57: a time budget per question. Every request gets at most 40 s and what is left of 60 s; the
one timeout retry (D45) runs only if at least 15 s remain; a spent budget ends the loop and the
template answers from the results so far. Time is simulated: the provider "takes" seconds on a
fake clock, so these tests do not wait.
"""

import logging

import pytest

from northline.assistant import loop, template
from northline.assistant.loop import Conversation, ask
from northline.assistant.providers.base import ProviderError
from northline.assistant.providers.scripted import ScriptedProvider, ScriptedTurn

RANK = ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})])
TEXT = ScriptedTurn(text="Alpha ranks first.")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TimedProvider(ScriptedProvider):
    """Each step is (seconds the model takes, turn). Past the request's timeout it is a timeout."""

    def __init__(self, clock, steps):
        super().__init__([turn for _, turn in steps])
        self.clock, self.seconds = clock, [s for s, _ in steps]

    def respond(self, instructions, history, tools, tool_choice, timeout=None):
        took = self.seconds.pop(0)
        if timeout is not None and took > timeout:
            self.clock.now += timeout
            self._turns.pop(0)
            self.requests.append({"timeout": timeout, "timed_out": True})
            raise ProviderError("timeout", "APITimeoutError")
        self.clock.now += took
        return super().respond(instructions, history, tools, tool_choice, timeout)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(loop, "_clock", c)
    return c


def run(config, snapshot, provider):
    return ask(config, provider, Conversation("c", "u", snapshot), "Which hubs are worst in winter?")


def test_d57_a_hang_is_cut_at_40_s_and_the_retry_gets_the_rest(config, snapshot, clock):
    p = TimedProvider(clock, [(300, RANK), (2, RANK), (1, TEXT)])
    out = run(config, snapshot, p)
    assert [r["timeout"] for r in p.requests] == [40, 20, 18]  # 60 - 40, then 60 - 42
    assert out.provider_retries == ["timeout: APITimeoutError"] and out.provider_error is None
    assert out.answer.narrative_source == "model" and clock.now - 1000 == 43


def test_d57_a_slow_answer_inside_the_cap_is_kept(config, snapshot, clock):
    p = TimedProvider(clock, [(30, RANK), (25, TEXT)])  # the slowest recorded answer was 29.6 s
    out = run(config, snapshot, p)
    assert [r["timeout"] for r in p.requests] == [40, 30]
    assert out.answer.narrative_source == "model" and out.provider_retries == []


def test_d57_two_hangs_end_within_the_budget_with_the_no_result_message(config, snapshot, clock):
    p = TimedProvider(clock, [(300, RANK), (300, RANK)])
    out = run(config, snapshot, p)
    assert clock.now - 1000 == 60  # 40 + 20, not 240 as with two SDK retries before D57
    assert out.provider_error == "timeout: APITimeoutError" and out.answer.narrative == template.NO_RESULT_ANSWER


def test_d57_no_retry_when_less_than_15_s_remain_and_the_results_so_far_answer(config, snapshot, clock):
    p = TimedProvider(clock, [(35, RANK), (300, TEXT), (1, TEXT)])
    out = run(config, snapshot, p)
    assert [r["timeout"] for r in p.requests] == [40, 25]  # the second times out at 60 s: no retry
    assert out.provider_retries == [] and out.provider_error == "timeout: APITimeoutError"
    assert out.answer.narrative_source == "template" and out.answer.results[0].kind == "ranking"


def test_d57_a_spent_budget_stops_before_another_request(config, snapshot, clock):
    p = TimedProvider(clock, [(35, RANK), (24.5, RANK), (1, TEXT)])  # 59.5 s used after two tool turns
    out = run(config, snapshot, p)
    assert len(p.requests) == 2 and "question time budget of 60 s spent (D57)" in out.provider_error
    assert out.answer.narrative_source == "template" and out.answer.results


def test_d57_the_sdk_does_not_retry_silently_and_each_request_gets_its_timeout(config, monkeypatch):
    """Before D57 the OpenAI client retried a timed-out request itself (max_retries=1), unrecorded."""
    from northline.assistant.providers.xai_responses import XAIResponsesProvider

    monkeypatch.setenv(config.settings.llm.api_key_env, "xai-test-key-not-real")
    provider = XAIResponsesProvider(config.settings.llm)
    client = provider._get_client()
    assert client.max_retries == 0
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        raise RuntimeError("stop")

    monkeypatch.setattr(client.responses, "create", create)
    with pytest.raises(RuntimeError):
        provider.respond("i", [], [], "auto", timeout=17.5)
    assert seen["timeout"] == 17.5


def test_d57_the_server_logs_when_a_question_starts(make_ask_client, caplog):
    client, _, _ = make_ask_client([RANK, TEXT])
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers={"Authorization": "Bearer token-one"})
    assert any(r.getMessage().startswith("ask started: user analyst1, conversation ") for r in caplog.records)
