"""The one interface between the assistant and any LLM vendor (research.md R6).

History items use the Responses API shapes (user messages, `function_call`,
`function_call_output`, and the model's own output items appended unchanged), so the server
keeps the whole conversation and nothing depends on state stored by the vendor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from northline.config import Config


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | str  # a string when the model sent invalid JSON


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0  # part of output_tokens
    cached_tokens: int = 0  # part of input_tokens, billed at the cached-input price

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.reasoning_tokens += other.reasoning_tokens
        self.cached_tokens += other.cached_tokens


@dataclass
class ProviderTurn:
    text: str | None
    tool_calls: list[ToolCall]
    history_items: list[dict[str, Any]]
    usage: Usage = field(default_factory=Usage)


class ProviderError(RuntimeError):
    """The provider failed, timed out, refused or is not configured.

    `kind` is one of: error, timeout, refusal, not_configured. `retryable` (D57): a failure that
    the same request may not meet again: a timeout, a lost connection, HTTP 429 or a 5xx. A policy
    refusal (403) or another 4xx is the request itself, so it is never retried. A timeout is
    retryable unless the caller says otherwise.
    """

    def __init__(self, kind: str, detail: str, retryable: bool | None = None):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail
        self.retryable = kind == "timeout" if retryable is None else retryable


class LLMProvider(Protocol):
    name: str
    model: str

    def respond(
        self,
        instructions: str,
        history: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str,
        timeout: float | None = None,  # D57: seconds this one request may take
    ) -> ProviderTurn: ...


def get_provider(cfg: Config) -> LLMProvider:
    """The adapter named in `[llm].provider`."""
    name = cfg.settings.llm.provider
    if name == "xai":
        from northline.assistant.providers.xai_responses import XAIResponsesProvider

        return XAIResponsesProvider(cfg.settings.llm)
    if name == "scripted":
        raise ValueError("the scripted provider is for tests and is passed to create_app directly")
    raise ValueError(f"unknown LLM provider {name!r} in [llm].provider")
