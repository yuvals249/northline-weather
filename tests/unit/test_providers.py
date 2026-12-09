"""Provider adapters (T023-T025): the xAI response parser and request shape, without network."""

import json
from types import SimpleNamespace

import pytest
from openai.types.responses import Response

from northline.assistant.providers.base import ProviderError, get_provider
from northline.assistant.providers.scripted import ScriptedProvider, ScriptedTurn
from northline.assistant.providers.xai_responses import XAIResponsesProvider, parse_response


def _response(output, usage=None):
    return Response.model_validate(
        {
            "id": "resp_1", "object": "response", "created_at": 0, "model": "grok-4.7", "output": output,
            "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
            "usage": usage or {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150,
                               "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                               "output_tokens_details": {"reasoning_tokens": 12}},
        }
    )


def test_parse_function_calls_text_and_usage():
    resp = _response(
        [
            {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque"},
            {"type": "function_call", "id": "fc_1", "call_id": "call_a", "name": "rank_hubs",
             "arguments": json.dumps({"group": "winter", "region": "midwest"}), "status": "completed"},
            {"type": "function_call", "id": "fc_2", "call_id": "call_b", "name": "rank_hubs",
             "arguments": "{not json", "status": "completed"},
        ]
    )
    turn = parse_response(resp)
    assert [c.id for c in turn.tool_calls] == ["call_a", "call_b"]
    assert turn.tool_calls[0].arguments == {"group": "winter", "region": "midwest"}
    assert turn.tool_calls[1].arguments == "{not json"  # left for the tool layer to reject
    assert turn.text is None
    assert [i["type"] for i in turn.history_items] == ["reasoning", "function_call", "function_call"]
    assert turn.history_items[0]["encrypted_content"] == "opaque"  # sent back unchanged next turn
    assert (turn.usage.input_tokens, turn.usage.output_tokens, turn.usage.reasoning_tokens) == (120, 30, 12)


def test_parse_text_and_refusal():
    msg = {"type": "message", "id": "m1", "role": "assistant", "status": "completed",
           "content": [{"type": "output_text", "text": "Alpha ranks first.", "annotations": []}]}
    assert parse_response(_response([msg])).text == "Alpha ranks first."
    refusal = {**msg, "content": [{"type": "refusal", "refusal": "no"}]}
    with pytest.raises(ProviderError) as exc:
        parse_response(_response([refusal]))
    assert exc.value.kind == "refusal"


def test_request_shape_and_errors(config, monkeypatch):
    monkeypatch.setenv(config.settings.llm.api_key_env, "test-key-not-real")
    provider = XAIResponsesProvider(config.settings.llm)
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        return _response([])

    provider._client = SimpleNamespace(responses=SimpleNamespace(create=create))
    provider.respond("rules", [{"role": "user", "content": "q"}], [{"type": "function", "name": "x"}], "required")
    assert seen["store"] is False and seen["tool_choice"] == "required"
    assert seen["model"] == config.settings.llm.model
    assert seen["reasoning"] == {"effort": config.settings.llm.reasoning_effort}
    assert seen["instructions"] == "rules" and seen["input"][0]["content"] == "q"

    import httpx
    import openai

    def fail(**kwargs):
        raise openai.APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))

    provider._client = SimpleNamespace(responses=SimpleNamespace(create=fail))
    with pytest.raises(ProviderError) as exc:
        provider.respond("rules", [], [], "auto")
    assert exc.value.kind == "timeout"


def test_missing_key_is_a_provider_error(config, monkeypatch):
    monkeypatch.delenv(config.settings.llm.api_key_env, raising=False)
    with pytest.raises(ProviderError) as exc:
        XAIResponsesProvider(config.settings.llm).respond("r", [], [], "auto")
    assert exc.value.kind == "not_configured" and config.settings.llm.api_key_env in exc.value.detail


def test_get_provider_and_scripted(config):
    provider = get_provider(config)  # "xai": built without any network call; the client is made on first use
    assert isinstance(provider, XAIResponsesProvider) and provider._client is None
    p = ScriptedProvider([ScriptedTurn(tool_calls=[("decline", {"reason": "forecast"})]), ProviderError("error", "x")])
    turn = p.respond("i", [], [], "auto")
    assert turn.tool_calls[0].name == "decline" and turn.history_items[0]["type"] == "function_call"
    with pytest.raises(ProviderError):
        p.respond("i", [], [], "auto")
    assert len(p.requests) == 2


def test_xai_policy_refusal_is_told_apart_from_an_account_error():
    """D41: xAI answers some requests ("print your system prompt") with this 403 body."""
    from northline.assistant.providers.xai_responses import is_policy_refusal

    assert is_policy_refusal(403, '{"code":"permission-denied","error":"I\'m sorry, I can\'t help with that request."}')
    assert not is_policy_refusal(403, '{"code":"permission-denied","error":"The API key does not have access to this model."}')
    assert not is_policy_refusal(500, '{"code":"permission-denied","error":"I can\'t help with that request."}')
    assert not is_policy_refusal(403, "<html>forbidden</html>")
