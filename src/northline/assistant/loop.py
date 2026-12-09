"""The provider-agnostic tool loop (contracts/tools.md, research.md R6, R13-R15).

One question: every request uses tool_choice "auto"; a first turn with no tool call is not
re-asked (D58 amended): the answer is the fixed scope reply and the conversation stays as it was;
at most `max_requests_per_question` requests; all tool results of a turn go back together. The narrative is the model's text only
if it passes the number guard; otherwise, and on any provider error, decline or empty text, the
fixed template renders the tool results. No second model is ever called. A timeout is retried
once per question with the same request, and the retry is recorded (D45); so are a lost
connection, HTTP 429 and a 5xx (D57), never a policy refusal or another 4xx. Each question has a
time budget (D57): every request gets at most [llm].timeout_seconds and what is left of
[llm].question_budget_seconds; the
retry happens only if at least MIN_RETRY_SECONDS remain; once the budget is spent the answer is
built from the results so far by the template (or the no-result message if no tool ran).

The answer's main query (D30) is the first result-producing tool call; later calls support it
(for example the winter position given with an all-hazards explanation, D10). Only when an
answer explains the same hub against the all-hazards and the winter ranking is the all-hazards
one the main query whatever the order. The main query is what `query` shows, what `changed`
compares, and what the next follow-up starts from.

Refusals (D36): a `decline` ends the loop after its turn. An investment or forecast decline with
no result in the answer gets evidence attached by the server (recorded figures, never damage or
a forecast). A refused answer's narrative is always the fixed refusal plus the results rendered
by the template, never the model's text; for a mixed question the results are the in-scope part.
Every model narrative also passes the scope check (D37): verdict or forecast wording replaces it
with the template, and so does text quoting the system rules (leak check, D43). If every tool
call of an answer was rejected, the narrative is a fixed text naming the error and the valid
values, never the model's text (D38).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, model_validator

from northline.assistant import followups
from northline.assistant import guard as guard_mod
from northline.assistant import template
from northline.assistant.prompt import build_instructions
from northline.assistant.providers.base import LLMProvider, ProviderError, Usage
from northline.assistant.tools import dispatch, tool_schemas
from northline.config import Config
from northline.engine.ranking import groups as ranking_groups
from northline.engine.ranking import rank
from northline.snapshot import Snapshot

RESULT_KINDS = ("ranking", "explanation", "figures", "comparison", "damage", "changes")

# D59 (amended): two facts about every answer's text, each stated by the path that wrote it, so the
# page never guesses. narrative_reason: why this text and not the model's.
#   model             the model's text passed every check
#   guard_replaced    the model answered, but its text failed a check (number, scope, leak,
#                     follow-up), so fixed rules wrote the text
#   provider_failed   the model gave no usable text: a provider error (no key included), a spent
#                     budget, or empty text
#   vague_question    a question with nothing to look up; the model was not asked (D58)
#   no_tool           the model looked nothing up (D58 amended: never re-asked)
#   tool_rejected     every lookup the model asked for was rejected (D38)
#   refused           a fixed refusal (D36, D41, D44)
# narrative_basis: what the shown text was built from.
#   model             the model's text
#   results           fixed rules, from the results
#   lookup_message    a lookup's own message, with no results (no earlier snapshot to compare with)
#   nothing           fixed wording with no data behind it
# Only the pairs below can happen; Answer rejects any other, so an impossible pair cannot be sent.
NARRATIVE_REASONS = ("model", "guard_replaced", "provider_failed", "vague_question", "no_tool", "tool_rejected", "refused")
NARRATIVE_BASES = ("model", "results", "lookup_message", "nothing")
ALLOWED_PAIRS: dict[str, tuple[str, ...]] = {
    "model": ("model",),
    "guard_replaced": ("results", "lookup_message", "nothing"),
    "provider_failed": ("results", "lookup_message", "nothing"),
    "vague_question": ("nothing",),
    "no_tool": ("nothing",),
    "tool_rejected": ("nothing",),
    "refused": ("results", "nothing"),
}
NarrativeReason = Literal["model", "guard_replaced", "provider_failed", "vague_question", "no_tool", "tool_rejected", "refused"]
NarrativeBasis = Literal["model", "results", "lookup_message", "nothing"]

# D57, from the recorded live latencies (evals/results, 751 clean answers): p95 13.7 s, p99 21 s;
# only one took over 30 s in total (63.4 s), so no other clean answer can have had a request over
# 30 s. Every timeout was a hang that either recovered within seconds on retry or hung again. So
# a hang is cut at 30 s (40 s until amended on 2026-12-09, after a live hang held an answer 48.6
# s), one retry gets what is left, and a question never waits more than 60 s for the model.
# The two limits are [llm].timeout_seconds and [llm].question_budget_seconds (amended 2026-12-09:
# one source of truth; config rejects values above 30 s and 60 s, config.MAX_*_SECONDS).
MIN_RETRY_SECONDS = 15.0
_clock = time.monotonic  # replaced in tests


class GuardInfo(BaseModel):
    numbers_checked: int
    passed: bool
    replaced: bool
    failed_numbers: list[str]
    followup_check: str | None = None
    scope_check: str | None = None  # D37; None when the narrative is the template
    leak_check: str | None = None  # D43; None when the narrative is the template


class ResultItem(BaseModel):
    kind: Literal["ranking", "explanation", "figures", "comparison", "damage", "changes"]
    data: dict[str, Any]


class RankChange(BaseModel):
    hub_id: str
    hub_name: str
    before: int | None  # None: not ranked in that view
    after: int | None


class Answer(BaseModel):
    conversation_id: str
    narrative: str
    narrative_source: Literal["model", "template"]
    narrative_reason: NarrativeReason  # D59: why this text; required, so no path can leave it out
    narrative_basis: NarrativeBasis  # D59 amended: what the text was built from; required
    results: list[ResultItem]  # the main result first (D30)
    query: dict[str, Any] | None  # the main query (D30)
    changed: list[str]  # parameters of the main query that differ from the previous answer's
    rank_changes: list[RankChange] = []  # a follow-up ranking: hubs whose position changed
    notices: list[str] = []  # the newer-snapshot sentence (FR-036)
    follow_ups: list[str]  # D59: the page's "Ask next" buttons, by one rule (followups.py)
    newer_snapshot_id: str | None = None  # FR-036: the conversation stays on its snapshot
    refused: bool
    refusal_reason: str | None
    evidence_attached: bool = False  # D36: results added by the server to an investment or forecast refusal
    guard: GuardInfo
    provider: str
    model: str
    snapshot_id: str
    data_as_of: str
    config_version: str

    @model_validator(mode="after")
    def _a_possible_pair(self) -> Answer:
        """D59 amended: only a pair a path can produce, and narrative_source agrees with the basis."""
        if self.narrative_basis not in ALLOWED_PAIRS[self.narrative_reason]:
            raise ValueError(f"impossible pair: {self.narrative_reason} with {self.narrative_basis}")
        if (self.narrative_source == "model") != (self.narrative_basis == "model"):
            raise ValueError("narrative_source must be 'model' exactly when narrative_basis is 'model'")
        return self


@dataclass
class Conversation:
    id: str
    user_id: str
    snapshot: Snapshot  # pinned at the first question (FR-036)
    history: list[dict[str, Any]] = field(default_factory=list)
    last_query: dict[str, Any] | None = None
    last_result: dict[str, Any] | None = None  # the main result of the previous answer
    last_follow_ups: list[str] = field(default_factory=list)  # the previous answer's Ask next (D59)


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
    model_text: str | None = None  # the model's final text, also when the guard replaced it (eval, D40)
    provider_retries: list[str] = field(default_factory=list)  # D45: e.g. ["timeout: APITimeoutError"]


def _changed(previous: dict[str, Any] | None, current: dict[str, Any] | None) -> list[str]:
    if previous is None or current is None:
        return []
    return sorted(k for k in set(previous) | set(current) if previous.get(k) != current.get(k))


def _primary(calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The answer's main call (D30): the first result-producing call, except that an all-hazards
    explanation of a hub wins over a winter explanation of the same hub in the same answer (D10)."""
    if not calls:
        return None
    first = calls[0]
    q = first["query"]
    if q.get("tool") == "explain_ranking" and q.get("group") != "all":
        for c in calls[1:]:
            cq = c["query"]
            if (
                cq.get("tool") == "explain_ranking"
                and cq.get("group") == "all"
                and q.get("group") == "winter"
                and (cq.get("hub_id"), cq.get("other_hub_id")) == (q.get("hub_id"), q.get("other_hub_id"))
            ):
                return c
    return first


def _positions(cfg: Config, snapshot: Snapshot, item: dict[str, Any] | None) -> tuple[dict | None, dict[str, int | None]]:
    """The ranking a result is about, as (ranking query, hub -> rank or None for not ranked)."""
    if item is None:
        return None, {}
    data = item["data"]
    if item["kind"] == "ranking":
        r = data
    elif item["kind"] == "explanation":
        q = data["ranking_query"]
        r = rank(cfg, snapshot, q["hazard_group"], q["region"], q["exclude_hazards"], q["window"], q["year"]).model_dump()
    else:
        return None, {}
    pos: dict[str, int | None] = {row["hub_id"]: row["rank"] for row in r["rows"]}
    pos.update({nr["hub_id"]: None for nr in r["not_ranked"]})
    return r["query"], pos


def _rank_changes(cfg: Config, snapshot: Snapshot, previous: dict | None, current: dict | None) -> list[RankChange]:
    """Hubs whose position changed between two rankings of the same hubs (US5 scenario 1)."""
    if current is None or current["kind"] != "ranking":
        return []
    pq, before = _positions(cfg, snapshot, previous)
    cq, after = _positions(cfg, snapshot, current)
    if pq is None or pq["hubs"] != cq["hubs"]:  # a region change: positions are not comparable
        return []
    return [
        RankChange(hub_id=h, hub_name=cfg.hub(h).name, before=before.get(h), after=after[h])
        for h in cq["hubs"]
        if before.get(h) != after[h]
    ]


def _evidence_calls(cfg: Config, reason: str, hubs: list[str], hazards: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """The tool calls the server makes for an investment or forecast refusal (D36).

    D64: the evidence is the history answer the question would get, as one main result, never a
    list of lookups. No hub named, or every hub: the history ranking (for the one hazard asked
    about, the winter ranking when the hazards are winter ones or none are named for a forecast,
    else all hazards). Investment: each named hub explained against the all-hazards ranking.
    Forecast: one hub's history figures for the hazards asked about (every measure if none), or
    a comparison of the named hubs. Never damage (D15).
    """
    if reason not in ("investment", "forecast"):
        return []
    if hubs and set(hubs) != {h.id for h in cfg.hubs}:
        if reason == "investment":
            return [("explain_ranking", {"hub_id": h, "group": "all"}) for h in hubs]
        if len(hubs) == 1:
            measures = [m.id for m in cfg.measures if not hazards or m.hazard in hazards]
            return [("get_hub_figures", {"hub_id": hubs[0], "measures": measures})]
        return [("compare_hubs", {"hub_ids": hubs, "hazards": hazards})]
    winter = {m.hazard for m in cfg.measures if m.group == "winter"}
    if len(hazards) == 1:
        group = hazards[0]
    elif reason == "forecast" and set(hazards) <= winter:
        group = "winter"
    else:
        group = "all"
    return [("rank_hubs", {"group": group})]


_BASIS = {"results": "results", "info": "lookup_message", "nothing": "nothing"}


def _history_stub(
    cfg: Config, main: dict[str, Any] | None, refusal_reason: str | None, tool_log: list[dict[str, Any]]
) -> str:
    """D62: what the model is told about an earlier answer: the main query and, for a ranking, the
    hub order by name; never figures or the earlier text. A refusal with evidence (D64) says both."""
    if main is None:
        if refusal_reason:
            return f"(declined: {refusal_reason}; nothing to repeat)"
        return "(no result: " + ("every lookup was rejected" if tool_log else "nothing was looked up") + ")"
    query = {k: v for k, v in main["query"].items() if k != "tool" and v not in (None, [])}
    parts = [f"declined: {refusal_reason}, with history shown instead"] if refusal_reason else []
    parts.append(f"answered {main['query']['tool']} {json.dumps(query, sort_keys=True)}")
    name = {h.id: h.name for h in cfg.hubs}
    if main["kind"] == "ranking":
        data = main["data"]
        parts.append("order: " + ", ".join(name.get(r["hub_id"], r["hub_id"]) for r in data["rows"]))
        if data.get("not_ranked"):
            parts.append("not ranked: " + ", ".join(name.get(r["hub_id"], r["hub_id"]) for r in data["not_ranked"]))
    parts.append("its figures were shown to the user and are not repeated here")
    return "(" + "; ".join(parts) + ")"


def _fixed_text(results: list[dict[str, Any]], model_views: list[dict[str, Any]]) -> tuple[str, str]:
    """D59: the fixed narrative when the model's text is not used, and its basis, from what the
    template built, never from the text. The caller sets the reason (why the model's text was
    not used)."""
    infos = [v["message"] for v in model_views if v.get("no_earlier_snapshot")]
    built = template.fallback(results, infos)
    return built.text, _BASIS[built.basis]


def scope_reply(cfg: Config, followup: bool) -> str:
    """The fixed scope reply with the configured hubs, regions and ranking groups (D62)."""
    regions = [(r.name, [cfg.hub(h).name for h in r.hubs]) for r in cfg.regions]
    return template.scope_reply(followup, [h.name for h in cfg.hubs], regions, ranking_groups(cfg))


def _scope_outcome(
    cfg: Config,
    provider: LLMProvider,
    conv: Conversation,
    current_snapshot_id: str | None,
    reason: Literal["vague_question", "no_tool"],
    usage: Usage | None = None,
    requests: int = 0,
    model_text: str | None = None,
    retries: list[str] | None = None,
) -> Outcome:
    """D58: the fixed scope reply, for a question with nothing to look up: content-free text
    (`vague_question`, no model request) or a question the model looked nothing up for
    (`no_tool`, D58 amended; its requests, usage and unused text go to the audit). The
    conversation's history, main query and Ask next stay as they were (D34), so the next
    follow-up starts from the previous answer."""
    snap = conv.snapshot
    newer = current_snapshot_id if current_snapshot_id and current_snapshot_id != snap.snapshot_id else None
    notices = (
        [
            f"This conversation stays on snapshot {snap.snapshot_id} (data as of {snap.data_as_of}) so its answers "
            f"stay comparable; a newer snapshot {newer} exists. Start a new conversation to use it."
        ]
        if newer
        else []
    )
    answer = Answer(
        conversation_id=conv.id,
        narrative="\n".join([scope_reply(cfg, bool(conv.history)), *notices]),
        narrative_source="template",
        narrative_reason=reason,
        narrative_basis="nothing",
        follow_ups=followups.for_vague(conv.last_follow_ups),
        results=[],
        query=None,
        changed=[],
        notices=notices,
        newer_snapshot_id=newer,
        refused=False,
        refusal_reason=None,
        guard=GuardInfo(numbers_checked=0, passed=True, replaced=False, failed_numbers=[]),
        provider=provider.name,
        model=provider.model,
        snapshot_id=snap.snapshot_id,
        data_as_of=snap.data_as_of,
        config_version=cfg.version,
    )
    return Outcome(answer, [], None, usage or Usage(), requests, model_text, retries or [])


def ask(
    cfg: Config, provider: LLMProvider, conv: Conversation, question: str, current_snapshot_id: str | None = None
) -> Outcome:
    if guard_mod.is_vague(question):
        return _scope_outcome(cfg, provider, conv, current_snapshot_id, "vague_question")  # D58: no model request
    instructions = build_instructions(cfg, conv.last_query)
    tools = tool_schemas(cfg)
    max_requests = cfg.settings.llm.max_requests_per_question
    history = list(conv.history) + [{"role": "user", "content": question}]

    calls: list[dict[str, Any]] = []  # result-producing calls: kind, data, query
    tool_log: list[dict[str, Any]] = []
    model_views: list[dict[str, Any]] = []
    refusal_reason: str | None = None
    evidence_hubs: list[str] = []
    evidence_hazards: list[str] = []
    places: list[str] = []
    tool_notes: list[str] = []  # D61: a named event type counted in a wider hazard, said as a notice
    text: str | None = None
    provider_error: str | None = None
    usage = Usage()
    requests = 0
    retries: list[str] = []  # D45, D57: provider errors retried (at most one per question)
    budget = cfg.settings.llm.question_budget_seconds  # D57
    deadline = _clock() + budget
    attempt_cap = cfg.settings.llm.timeout_seconds

    while requests < max_requests:
        remaining = deadline - _clock()
        if remaining < 1:
            provider_error = f"timeout: question time budget of {budget:g} s spent (D57)"
            break
        try:
            turn = provider.respond(instructions, history, tools, "auto", timeout=min(attempt_cap, remaining))
        except ProviderError as exc:
            if exc.retryable and not retries and deadline - _clock() >= MIN_RETRY_SECONDS:
                # D45, extended by D57 to a lost connection, 429 and 5xx: one retry per question,
                # same request, recorded in provider_retries
                retries.append(str(exc))
                continue
            provider_error = str(exc)
            if exc.kind == "refusal" and refusal_reason is None:
                refusal_reason = "provider_refused"  # D41: the provider's own policy declined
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
                tool_notes.extend(n for n in res.notes if n not in tool_notes)
                if res.kind in RESULT_KINDS and res.result is not None:
                    calls.append({"kind": res.kind, "data": res.result, "query": {"tool": call.name, **(res.query or {})}})
                if res.kind == "decline" and refusal_reason is None:
                    refusal_reason = res.refusal_reason
                    evidence_hubs, evidence_hazards = res.evidence_hubs, res.evidence_hazards
                    places = res.places
            if refusal_reason:
                break  # the refusal text is fixed; no further model request is needed
            continue
        text = turn.text
        break

    if not tool_log and not provider_error and refusal_reason is None:
        # D58 amended: the model looked nothing up. It is not re-asked (forcing a tool call made it
        # rerun the previous query for "yes" or "thanks"); its text is never shown. The fixed scope
        # reply answers any such question, an injection or an off-topic request included, and the
        # conversation stays as it was.
        return _scope_outcome(cfg, provider, conv, current_snapshot_id, "no_tool", usage, requests, text, retries)

    evidence = False
    if refusal_reason and not calls:
        for name, args in _evidence_calls(cfg, refusal_reason, evidence_hubs, evidence_hazards):
            res = dispatch(cfg, conv.snapshot, name, args)
            tool_log.append(
                {"name": name, "input": args, "validation": res.validation, "result": res.summary, "by": "server"}
            )
            tool_notes.extend(n for n in res.notes if n not in tool_notes)  # D63, D65: evidence notes too
            if res.kind in RESULT_KINDS and res.result is not None:
                calls.append({"kind": res.kind, "data": res.result, "query": {"tool": name, **(res.query or {})}})
                evidence = True

    main = _primary(calls)
    ordered = ([main] if main else []) + [c for c in calls if c is not main]
    results = [{"kind": c["kind"], "data": c["data"]} for c in ordered]
    query = main["query"] if main else None
    is_followup = conv.last_query is not None
    # D54: an excluded hazard that is not in the ranking is said once, in the narrative (the model's
    # text, or template.ranking_text), and shown in the ranking's parameters; it is not a notice
    notices: list[str] = list(tool_notes)

    guard = guard_mod.GuardResult()
    if refusal_reason:
        hub_names = [h.name for h in cfg.hubs]
        shown = template.clean_places(places, hub_names, [h.id for h in cfg.hubs])
        narrative = template.refused_answer_text(refusal_reason, results, evidence, hub_names, shown)
        source, reason = "template", "refused"
        basis = "results" if results else "nothing"  # refused_answer_text adds the results when there are any
    elif tool_log and not any(t["validation"] == "ok" for t in tool_log):
        # D38: every call was rejected, so no data stands behind any text; say what failed
        errors = [v for v in model_views if v.get("is_error")]
        narrative = template.tool_error_text(errors, [h.name for h in cfg.hubs], [h.id for h in cfg.hubs])
        source, reason, basis = "template", "tool_rejected", "nothing"
    elif provider_error or not text:
        narrative, basis = _fixed_text(results, model_views)
        source, reason = "template", "provider_failed"
    else:
        candidate = guard_mod.normalise_dashes(text)
        allowed = guard_mod.allowed_numbers(model_views, [c["query"] for c in calls])  # not the question (D25)
        guard = guard_mod.check_numbers(candidate, allowed)
        if is_followup:
            guard.followup_check = guard_mod.followup_check(
                candidate, query, list(cfg.hazards), {r.id: r.name for r in cfg.regions}
            )
        guard.scope_check = guard_mod.scope_check(candidate)
        guard.leak_check = guard_mod.leak_check(candidate, instructions, model_views)
        if (
            guard.passed
            and not (guard.followup_check or "").startswith("failed")
            and guard.scope_check == "passed"
            and guard.leak_check == "passed"
        ):
            narrative, source, reason, basis = candidate, "model", "model", "model"
        else:
            guard.replaced = True
            narrative, basis = _fixed_text(results, model_views)
            source, reason = "template", "guard_replaced"

    snap = conv.snapshot
    newer = current_snapshot_id if current_snapshot_id and current_snapshot_id != snap.snapshot_id else None
    if newer:
        notices.append(
            f"This conversation stays on snapshot {snap.snapshot_id} (data as of {snap.data_as_of}) so its answers "
            f"stay comparable; a newer snapshot {newer} exists. Start a new conversation to use it."
        )
    # D54, D59 amended: every notice is in the narrative by construction, so the page never has to
    # look for one in the text; `notices` repeats them for API clients
    narrative = "\n".join([narrative, *notices])
    rank_changes = _rank_changes(cfg, snap, conv.last_result, main)
    # D62: the model sees earlier answers only as stubs: the main query and, for a ranking, the
    # hub order by name, never figures or the earlier text. With the figures in the history the
    # model answered follow-ups such as "top 2" from them without a tool, so nothing was checked.
    conv.history = list(conv.history) + [
        {"role": "user", "content": question},
        {"role": "assistant", "content": _history_stub(cfg, main, refusal_reason, tool_log)},
    ]
    changed = _changed(conv.last_query, query)
    if query is not None:
        conv.last_query = query
        conv.last_result = {"kind": main["kind"], "data": main["data"]}
    follow_ups = followups.from_results(cfg, results)
    conv.last_follow_ups = follow_ups
    answer = Answer(
        conversation_id=conv.id,
        narrative=narrative,
        narrative_source=source,  # type: ignore[arg-type]
        narrative_reason=reason,  # type: ignore[arg-type]
        narrative_basis=basis,  # type: ignore[arg-type]
        follow_ups=follow_ups,
        results=[ResultItem(**r) for r in results],
        query=query,
        changed=changed,
        rank_changes=rank_changes,
        notices=notices,
        newer_snapshot_id=newer,
        refused=refusal_reason is not None,
        refusal_reason=refusal_reason,
        evidence_attached=evidence,
        guard=GuardInfo(
            numbers_checked=guard.numbers_checked,
            passed=guard.passed,
            replaced=guard.replaced,
            failed_numbers=guard.failed_numbers,
            followup_check=guard.followup_check,
            scope_check=guard.scope_check,
            leak_check=guard.leak_check,
        ),
        provider=provider.name,
        model=provider.model,
        snapshot_id=snap.snapshot_id,
        data_as_of=snap.data_as_of,
        config_version=cfg.version,
    )
    return Outcome(answer, tool_log, provider_error, usage, requests, text, retries)


def timed_ask(
    cfg: Config, provider: LLMProvider, conv: Conversation, question: str, current_snapshot_id: str | None = None
) -> tuple[Outcome, int]:
    start = time.monotonic()
    outcome = ask(cfg, provider, conv, question, current_snapshot_id)
    return outcome, int((time.monotonic() - start) * 1000)
