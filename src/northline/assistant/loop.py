"""The provider-agnostic tool loop (contracts/tools.md, research.md R6, R13-R15).

One question: the first request uses tool_choice "auto"; a turn with no tool call is re-asked
once with "required" (decline is always a valid choice); at most `max_requests_per_question`
requests; all tool results of a turn go back together. The narrative is the model's text only
if it passes the number guard; otherwise, and on any provider error, decline or empty text, the
fixed template renders the tool results. No second model is ever called.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

from northline.assistant import guard as guard_mod
from northline.assistant import template
from northline.assistant.prompt import build_instructions
from northline.assistant.providers.base import LLMProvider, ProviderError, Usage
from northline.assistant.tools import dispatch, tool_schemas
from northline.config import Config
from northline.snapshot import Snapshot


class GuardInfo(BaseModel):
    numbers_checked: int
    passed: bool
    replaced: bool
    failed_numbers: list[str]
    followup_check: str | None = None


class ResultItem(BaseModel):
    kind: Literal["ranking", "explanation", "figures", "comparison", "damage"]
    data: dict[str, Any]


class Answer(BaseModel):
    conversation_id: str
    narrative: str
    narrative_source: Literal["model", "template"]
    results: list[ResultItem]
    query: dict[str, Any] | None
    changed: list[str]
    refused: bool
    refusal_reason: str | None
    guard: GuardInfo
    provider: str
    model: str
    snapshot_id: str
    data_as_of: str
    config_version: str


@dataclass
class Conversation:
    id: str
    user_id: str
    snapshot: Snapshot  # pinned at the first question (FR-036)
    history: list[dict[str, Any]] = field(default_factory=list)
    last_query: dict[str, Any] | None = None


class UnknownConversation(KeyError):
    pass


class ConversationStore:
    """In memory, by ID; a conversation belongs to the user who started it (research.md R15)."""

    def __init__(self) -> None:
        self._items: dict[str, Conversation] = {}
        self._lock = threading.Lock()

    def get_or_create(self, conversation_id: str | None, user_id: str, snapshot: Snapshot) -> Conversation:
        with self._lock:
            if conversation_id is None:
                conv = Conversation(uuid.uuid4().hex, user_id, snapshot)
                self._items[conv.id] = conv
                return conv
            conv = self._items.get(conversation_id)
            if conv is None or conv.user_id != user_id:
                raise UnknownConversation(conversation_id)
            return conv


@dataclass
class Outcome:
    """The answer plus what the audit record needs."""

    answer: Answer
    tool_calls: list[dict[str, Any]]
    provider_error: str | None
    usage: Usage
    model_requests: int


def _changed(previous: dict[str, Any] | None, current: dict[str, Any] | None) -> list[str]:
    if previous is None or current is None:
        return []
    return sorted(k for k in set(previous) | set(current) if previous.get(k) != current.get(k))


def ask(cfg: Config, provider: LLMProvider, conv: Conversation, question: str) -> Outcome:
    instructions = build_instructions(cfg)
    tools = tool_schemas(cfg)
    max_requests = cfg.settings.llm.max_requests_per_question
    history = list(conv.history) + [{"role": "user", "content": question}]

    results: list[dict[str, Any]] = []
    query: dict[str, Any] | None = None
    tool_log: list[dict[str, Any]] = []
    model_views: list[dict[str, Any]] = []
    refusal_reason: str | None = None
    text: str | None = None
    provider_error: str | None = None
    usage = Usage()
    requests = 0
    tool_choice = "auto"
    reasked = False

    while requests < max_requests:
        try:
            turn = provider.respond(instructions, history, tools, tool_choice)
        except ProviderError as exc:
            provider_error = str(exc)
            break
        requests += 1
        usage.add(turn.usage)
        history.extend(turn.history_items)
        if turn.tool_calls:
            for call in turn.tool_calls:
                res = dispatch(cfg, conv.snapshot, call.name, call.arguments)
                tool_log.append(
                    {"name": call.name, "input": call.arguments, "validation": res.validation, "result": res.summary}
                )
                history.append(
                    {"type": "function_call_output", "call_id": call.id, "output": json.dumps(res.output, sort_keys=True)}
                )
                model_views.append(res.output)
                if res.kind in ("ranking", "explanation", "figures", "comparison", "damage") and res.result is not None:
                    results.append({"kind": res.kind, "data": res.result})
                    query = {"tool": call.name, **(res.query or {})}
                if res.kind == "decline":
                    refusal_reason = res.refusal_reason
            if refusal_reason:
                break  # the refusal text is fixed; no further model request is needed
            tool_choice = "auto"
            continue
        if not tool_log and not reasked:
            reasked = True  # no tool call at all: ask once more, requiring one
            tool_choice = "required"
            continue
        text = turn.text
        break

    guard = guard_mod.GuardResult()
    if refusal_reason:
        narrative, source = template.refusal_text(refusal_reason), "template"
    elif not tool_log and not provider_error:
        # no tool ran even after the re-ask: the model's own text is never the answer
        narrative, source = template.NO_TOOL_ANSWER, "template"
    elif provider_error or not text:
        narrative, source = template.answer_text(results), "template"
    else:
        candidate = guard_mod.normalise_dashes(text)
        allowed = guard_mod.allowed_numbers(model_views, query or {})  # not the question (D25)
        guard = guard_mod.check_numbers(candidate, allowed)
        if guard.passed:
            narrative, source = candidate, "model"
        else:
            guard.replaced = True
            narrative, source = template.answer_text(results), "template"

    conv.history = history
    changed = _changed(conv.last_query, query)
    if query is not None:
        conv.last_query = query
    snap = conv.snapshot
    answer = Answer(
        conversation_id=conv.id,
        narrative=narrative,
        narrative_source=source,  # type: ignore[arg-type]
        results=[ResultItem(**r) for r in results],
        query=query,
        changed=changed,
        refused=refusal_reason is not None,
        refusal_reason=refusal_reason,
        guard=GuardInfo(
            numbers_checked=guard.numbers_checked,
            passed=guard.passed,
            replaced=guard.replaced,
            failed_numbers=guard.failed_numbers,
            followup_check=guard.followup_check,
        ),
        provider=provider.name,
        model=provider.model,
        snapshot_id=snap.snapshot_id,
        data_as_of=snap.data_as_of,
        config_version=cfg.version,
    )
    return Outcome(answer, tool_log, provider_error, usage, requests)


def timed_ask(cfg: Config, provider: LLMProvider, conv: Conversation, question: str) -> tuple[Outcome, int]:
    start = time.monotonic()
    outcome = ask(cfg, provider, conv, question)
    return outcome, int((time.monotonic() - start) * 1000)
