"""A provider that replays fixed turns, for tests: no network, records every request."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any

from northline.assistant.providers.base import ProviderError, ProviderTurn, ToolCall, Usage


@dataclass
class ScriptedTurn:
    text: str | None = None
    tool_calls: list[tuple[str, dict[str, Any] | str]] = field(default_factory=list)


class ScriptedProvider:
    name = "scripted"

    def __init__(self, turns: list[ScriptedTurn | ProviderError], model: str = "scripted-model"):
        self.model = model
        self._turns = list(turns)
        self.requests: list[dict[str, Any]] = []
        self._calls = 0

    def respond(self, instructions, history, tools, tool_choice, timeout=None) -> ProviderTurn:
        self.requests.append(
            {
                "instructions": instructions, "history": copy.deepcopy(history), "tools": tools,
                "tool_choice": tool_choice, "timeout": timeout,
            }
        )
        if not self._turns:
            raise ProviderError("error", "scripted provider has no more turns")
        turn = self._turns.pop(0)
        if isinstance(turn, ProviderError):
            raise turn
        calls, items = [], []
        for name, args in turn.tool_calls:
            self._calls += 1
            call_id = f"call_{self._calls}"
            calls.append(ToolCall(call_id, name, args))
            items.append(
                {
                    "type": "function_call",
                    "call_id": call_id,
                    "name": name,
                    "arguments": args if isinstance(args, str) else json.dumps(args),
                }
            )
        if turn.text is not None:
            items.append(
                {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": turn.text}]}
            )
        return ProviderTurn(turn.text, calls, items, Usage(input_tokens=100, output_tokens=20))
