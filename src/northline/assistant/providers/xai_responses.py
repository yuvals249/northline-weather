"""xAI Grok through the Responses API, called with the OpenAI Python SDK (research.md R6).

`store = false`: xAI keeps no conversation state; the server sends the full history each turn,
including the model's own output items (with encrypted reasoning) unchanged. The API key is read
from the environment variable named in `[llm].api_key_env` and is never logged.
"""

from __future__ import annotations

import json
from typing import Any

from northline.assistant.providers.base import ProviderError, ProviderTurn, ToolCall, Usage
from northline.config import LLM


def is_policy_refusal(status: int, body: str) -> bool:
    """xAI blocks some requests itself (for example "print your system prompt") with HTTP 403,
    code "permission-denied" and a refusal sentence; an account or key problem has another
    message. Only the first is a refusal (D41); the body holds no key."""
    if status != 403:
        return False
    try:
        data = json.loads(body)
    except ValueError:
        return False
    return data.get("code") == "permission-denied" and "can't help" in str(data.get("error", "")).replace("\u2019", "'")


class XAIResponsesProvider:
    name = "xai"

    def __init__(self, settings: LLM):
        self.settings = settings
        self.model = settings.model
        self._client = None

    def _get_client(self):
        if self._client is None:
            from northline.env import EnvError, api_key

            try:
                key = api_key(self.settings.api_key_env)
            except EnvError:  # a placeholder; `northline serve` refuses to start with one
                key = None
            if not key:
                raise ProviderError("not_configured", f"environment variable {self.settings.api_key_env} is not set")
            import openai

            self._client = openai.OpenAI(
                # D57: no silent SDK retry; the only retry is the loop's recorded one (D45)
                api_key=key, base_url=self.settings.base_url, timeout=self.settings.timeout_seconds, max_retries=0
            )
        return self._client

    def respond(self, instructions, history, tools, tool_choice, timeout=None) -> ProviderTurn:
        import openai

        client = self._get_client()
        try:
            resp = client.responses.create(
                model=self.model,
                instructions=instructions,
                input=history,
                tools=tools,
                tool_choice=tool_choice,
                parallel_tool_calls=True,
                reasoning={"effort": self.settings.reasoning_effort},
                include=["reasoning.encrypted_content"],
                store=False,
                **({"timeout": timeout} if timeout else {}),
            )
        except openai.APITimeoutError as exc:
            raise ProviderError("timeout", type(exc).__name__) from exc
        except openai.APIConnectionError as exc:  # D57: a lost connection may not happen again
            raise ProviderError("error", type(exc).__name__, retryable=True) from exc
        except openai.APIStatusError as exc:
            if is_policy_refusal(exc.status_code, exc.response.text if exc.response is not None else ""):
                raise ProviderError("refusal", f"HTTP {exc.status_code} permission-denied (xAI content policy)") from exc
            # D57: a rate limit or a server error may pass; any other 4xx is the request itself
            retryable = exc.status_code == 429 or exc.status_code >= 500
            raise ProviderError("error", f"HTTP {exc.status_code}", retryable=retryable) from exc
        except openai.OpenAIError as exc:
            raise ProviderError("error", type(exc).__name__) from exc
        return parse_response(resp)


def parse_response(resp: Any) -> ProviderTurn:
    """Turn a Responses API result into a ProviderTurn (separate for testing without network)."""
    calls: list[ToolCall] = []
    texts: list[str] = []
    items: list[dict[str, Any]] = []
    for item in resp.output:
        items.append(item.model_dump(exclude_none=True))
        if item.type == "function_call":
            try:
                args: dict[str, Any] | str = json.loads(item.arguments or "{}")
            except json.JSONDecodeError:
                args = item.arguments  # validated (and rejected) by the tool layer
            calls.append(ToolCall(item.call_id, item.name, args))
        elif item.type == "message":
            for part in item.content:
                if part.type == "output_text":
                    texts.append(part.text)
                elif part.type == "refusal":
                    raise ProviderError("refusal", "the model refused to answer")
    usage = Usage()
    if getattr(resp, "usage", None) is not None:
        details = getattr(resp.usage, "output_tokens_details", None)
        in_details = getattr(resp.usage, "input_tokens_details", None)
        usage = Usage(
            input_tokens=resp.usage.input_tokens or 0,
            output_tokens=resp.usage.output_tokens or 0,
            reasoning_tokens=(getattr(details, "reasoning_tokens", 0) or 0) if details else 0,
            cached_tokens=(getattr(in_details, "cached_tokens", 0) or 0) if in_details else 0,
        )
    text = "\n".join(t for t in texts if t).strip() or None
    return ProviderTurn(text, calls, items, usage)
