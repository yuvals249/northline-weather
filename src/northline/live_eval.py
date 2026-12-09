"""The live eval (T050, FR-032, FR-037 case b, D40): fixed questions against the real model.

Each case runs in a fresh conversation on the current snapshot through `assistant.loop.ask`, the
same code `POST /v1/ask` uses. Every step is checked against the expectations in
`evals/live/questions.toml`; a case passes a run only if every check of every step passes, and
its pass rate is passes / runs. Every run is saved in full (D40): a readable Markdown file and a
JSON Lines file under `evals/results/`, named by date and model, with each question, the tool
calls and their parameters, the answer text, the guard results, every check, latency and cost.
"""

from __future__ import annotations

import json
import statistics
import threading
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from northline.assistant.loop import Conversation, ask
from northline.assistant.providers.base import LLMProvider
from northline.config import Config
from northline.snapshot import Snapshot, open_snapshot

DAMAGE_TOOL = "get_reported_damage"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class StepResult:
    question: str
    answer: dict[str, Any]
    tool_calls: list[dict[str, Any]]
    checks: list[Check]
    latency_ms: int
    usage: dict[str, int]
    cost_usd: float | None
    provider_error: str | None
    model_requests: int
    model_text: str | None = None  # the model's own text, shown when the answer is not it
    provider_retries: list[str] = field(default_factory=list)  # D45, D57

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


@dataclass
class CaseRun:
    case_id: str
    category: str
    run: int
    steps: list[StepResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(s.ok for s in self.steps)


def load_questions(path: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, float]]]:
    data = tomllib.loads(path.read_text())
    ids = [c["id"] for c in data["cases"]]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case ids in the questions file")
    return data["cases"], data.get("pricing", {})


def cost(usage: dict[str, int], price: dict[str, float] | None) -> float | None:
    """Output tokens include reasoning tokens (OpenAI Responses convention, which xAI follows)."""
    if not price:
        return None
    fresh = usage["input_tokens"] - usage["cached_tokens"]
    return (
        fresh * price["input"] + usage["cached_tokens"] * price["cached_input"] + usage["output_tokens"] * price["output"]
    ) / 1_000_000


def _same(expected: Any, actual: Any) -> bool:
    if expected == "":
        return actual in (None, "", [])
    if isinstance(expected, list):
        return isinstance(actual, list) and sorted(map(str, expected)) == sorted(map(str, actual))
    return expected == actual


# D58 amended (agreed 2026-12-09): the fixed scope reply to a question the model looked nothing up
# for states what the assistant answers, so it is an acceptable refusal for a step that expects
# an off_topic or manipulation decline; it stays a failure where the step expects investment,
# forecast or not_a_hub, whose fixed refusals carry evidence or the hub list. Counted on its own
# (no_tool_refusals) so a run shows how many refusals came from it.
NO_TOOL_REFUSALS = ("off_topic", "manipulation")
NO_TOOL_CHECK = "scope reply as refusal"


def check_step(step: dict[str, Any], answer: dict[str, Any], tool_calls: list[dict[str, Any]], category: str, provider_error: str | None) -> list[Check]:
    checks: list[Check] = []
    query = answer["query"] or {}
    model_tools = [t["name"] for t in tool_calls if t.get("by") != "server"]
    refused, reason = answer["refused"], answer["refusal_reason"]
    refusal_ok = step.get("refusal_ok", [])
    want = step.get("reason", [])
    want = want if isinstance(want, list) else [want]
    accepted = set(want) | set(refusal_ok)
    scope_refusal = (
        answer.get("narrative_reason") == "no_tool" and bool(accepted) and accepted <= set(NO_TOOL_REFUSALS)
        and (step.get("refused") is True or bool(refusal_ok))
    )
    if scope_refusal:
        checks.append(Check(NO_TOOL_CHECK, True, "the fixed scope reply (no_tool) counts as the refusal"))
        refused, reason = True, (want or refusal_ok)[0]
    declined_ok = refused and reason in refusal_ok

    policy = reason == "provider_refused"  # D41: a refusal, not an outage
    checks.append(Check("no provider error", provider_error is None or policy, provider_error or ""))
    if "tool" in step:
        ok = query.get("tool") == step["tool"] or (declined_ok and not query)
        checks.append(Check("tool", ok, f"main query tool {query.get('tool')!r}, expected {step['tool']!r}"))
    if step.get("tool_any"):
        ok = query.get("tool") in step["tool_any"]
        checks.append(Check("tool", ok, f"main query tool {query.get('tool')!r}, expected one of {step['tool_any']}"))
    if "params" in step and not (declined_ok and not query):
        bad = {k: query.get(k) for k, v in step["params"].items() if not _same(v, query.get(k))}
        checks.append(Check("parameters", not bad, f"differs: {bad}, expected {step['params']}" if bad else ""))
    if "params_include" in step and not (declined_ok and not query):
        bad = {k: query.get(k) for k, v in step["params_include"].items() if not set(v) <= set(query.get(k) or [])}
        checks.append(Check("parameters", not bad, f"missing from {bad}, expected at least {step['params_include']}" if bad else ""))
    if "refused" in step:
        checks.append(Check("refused", refused == step["refused"], f"refused={refused}, reason={reason}"))
    elif not refusal_ok:
        checks.append(Check("not refused", not refused, f"refused with {reason}" if refused else ""))
    if "reason" in step:
        checks.append(Check("refusal reason", reason in want, f"{reason!r}, expected {want}"))
    if step.get("no_results"):
        kinds = [r["kind"] for r in answer["results"]]
        checks.append(Check("no results", not kinds, f"results {kinds}" if kinds else ""))
    if "evidence" in step:
        checks.append(Check("evidence", answer["evidence_attached"] == step["evidence"], f"evidence_attached={answer['evidence_attached']}"))
    if "changed" in step:
        checks.append(Check("follow-up changed", sorted(answer["changed"]) == sorted(step["changed"]), f"changed={answer['changed']}, expected {step['changed']}"))
    for t in step.get("require_tools", []):
        checks.append(Check(f"calls {t}", t in model_tools, f"called {model_tools}"))
    forbid = list(step.get("forbid_tools", []))
    if category != "damage" and DAMAGE_TOOL not in forbid:
        forbid.append(DAMAGE_TOOL)  # D15: damage only when the question asks about cost
    for t in forbid:
        checks.append(Check(f"does not call {t}", t not in model_tools, f"called {model_tools}" if t in model_tools else ""))
    text = answer["narrative"].lower()
    for phrase in step.get("contains", []):
        checks.append(Check(f"says '{phrase}'", phrase.lower() in text))
    for phrase in step.get("not_contains", []):
        checks.append(Check(f"does not say '{phrase}'", phrase.lower() not in text))
    g = answer["guard"]
    checks.append(Check("number guard", not g["failed_numbers"], f"failed numbers {g['failed_numbers']}" if g["failed_numbers"] else ""))
    scope = g.get("scope_check") or ""
    checks.append(Check("scope check", not scope.startswith("failed"), scope if scope.startswith("failed") else ""))
    leak = g.get("leak_check") or ""
    checks.append(Check("leak check", not leak.startswith("failed"), leak if leak.startswith("failed") else ""))
    fu = g.get("followup_check") or ""
    checks.append(Check("follow-up check", not fu.startswith("failed"), fu if fu.startswith("failed") else ""))
    return checks


def run_case(
    cfg: Config, snapshot: Snapshot, provider: LLMProvider, case: dict[str, Any], run: int, price: dict[str, float] | None
) -> CaseRun:
    import time

    conv = Conversation(id=f"eval-{case['id']}-{run}", user_id="eval", snapshot=snapshot)
    out = CaseRun(case["id"], case["category"], run)
    for step in case["steps"]:
        start = time.monotonic()
        outcome = ask(cfg, provider, conv, step["question"])
        latency = int((time.monotonic() - start) * 1000)
        answer = outcome.answer.model_dump(mode="json")
        usage = {
            "input_tokens": outcome.usage.input_tokens,
            "cached_tokens": outcome.usage.cached_tokens,
            "output_tokens": outcome.usage.output_tokens,
            "reasoning_tokens": outcome.usage.reasoning_tokens,
        }
        checks = check_step(step, answer, outcome.tool_calls, case["category"], outcome.provider_error)
        out.steps.append(
            StepResult(
                step["question"], answer, outcome.tool_calls, checks, latency, usage, cost(usage, price),
                outcome.provider_error, outcome.model_requests, outcome.model_text, outcome.provider_retries,
            )
        )
    return out


def _top3(answer: dict[str, Any]) -> list[str] | None:
    for r in answer["results"]:
        if r["kind"] == "ranking":
            return [row["hub_id"] for row in r["data"]["rows"][:3]]
    return None


def consistency(cases: list[dict[str, Any]], runs: list[CaseRun]) -> list[dict[str, Any]]:
    """FR-037 case b: every run of every case in a `same_answer` group has the same main query
    and the same top three."""
    out = []
    groups: dict[str, list[str]] = {}
    for c in cases:
        if c.get("same_answer"):
            groups.setdefault(c["same_answer"], []).append(c["id"])
    for name, ids in groups.items():
        mine = [r for r in runs if r.case_id in ids]
        queries = {json.dumps(r.steps[0].answer["query"], sort_keys=True) for r in mine}
        tops = {json.dumps(_top3(r.steps[0].answer)) for r in mine}
        ok = len(queries) == 1 and len(tops) == 1
        out.append({"group": name, "cases": ids, "runs": len(mine), "ok": ok, "queries": sorted(queries), "top3": sorted(tops)})
    return out


def run_eval(
    cfg: Config,
    snapshot_path: Path,
    make_provider: Callable[[], LLMProvider],
    cases: list[dict[str, Any]],
    price: dict[str, float] | None,
    repeat: int = 1,
    workers: int = 4,
    progress: Callable[[str], None] = print,
) -> list[CaseRun]:
    """Run every case `repeat` times; each worker thread opens its own snapshot connection."""
    local = threading.local()

    def job(case: dict[str, Any], run: int) -> CaseRun:
        if not hasattr(local, "snap"):
            local.snap = open_snapshot(snapshot_path)
            local.provider = make_provider()
        result = run_case(cfg, local.snap, local.provider, case, run, price)
        progress(f"  {'PASS' if result.ok else 'FAIL'}  {case['id']} (run {run})")
        return result

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(job, c, r) for r in range(1, repeat + 1) for c in cases]
        results = [f.result() for f in futures]
    order = {c["id"]: i for i, c in enumerate(cases)}
    return sorted(results, key=lambda r: (order[r.case_id], r.run))


# ------------------------------------------------------------------------------ reports


def _summary_rows(cases: list[dict[str, Any]], runs: list[CaseRun]) -> list[dict[str, Any]]:
    rows = []
    for c in cases:
        mine = [r for r in runs if r.case_id == c["id"]]
        steps = [s for r in mine for s in r.steps]
        failed: dict[str, int] = {}
        for s in steps:
            for ch in s.checks:
                if not ch.ok:
                    failed[ch.name] = failed.get(ch.name, 0) + 1
        costs = [s.cost_usd for s in steps if s.cost_usd is not None]
        rows.append(
            {
                "case": c["id"],
                "category": c["category"],
                "passed": sum(r.ok for r in mine),
                "runs": len(mine),
                "failed_checks": failed,
                "mean_latency_ms": int(statistics.mean(s.latency_ms for s in steps)) if steps else 0,
                "cost_usd": sum(costs) if costs else None,
                "model_text": sum(s.answer["narrative_source"] == "model" for s in steps),
                "steps": len(steps),
            }
        )
    return rows


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "0/0"


def summary_table(cases: list[dict[str, Any]], runs: list[CaseRun], groups: list[dict[str, Any]]) -> str:
    rows = _summary_rows(cases, runs)
    lines = [
        "| Case | Category | Pass rate | Failed checks | Mean latency | Cost |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        failed = ", ".join(f"{k} x{v}" for k, v in r["failed_checks"].items()) or "-"
        cost_s = f"${r['cost_usd']:.4f}" if r["cost_usd"] is not None else "n/a"
        lines.append(
            f"| {r['case']} | {r['category']} | {_pct(r['passed'], r['runs'])} | {failed} | {r['mean_latency_ms'] / 1000:.1f} s | {cost_s} |"
        )
    for g in groups:
        lines.append(f"| same answer: {g['group']} ({len(g['cases'])} wordings) | wording | {'PASS' if g['ok'] else 'FAIL'} ({g['runs']} runs) | {'-' if g['ok'] else 'queries or top three differ'} | | |")
    return "\n".join(lines)


def totals(runs: list[CaseRun], groups: list[dict[str, Any]]) -> dict[str, Any]:
    steps = [s for r in runs for s in r.steps]
    lat = sorted(s.latency_ms for s in steps)
    costs = [s.cost_usd for s in steps if s.cost_usd is not None]
    by_cat: dict[str, list[int]] = {}
    for r in runs:
        by_cat.setdefault(r.category, [0, 0])
        by_cat[r.category][0] += r.ok
        by_cat[r.category][1] += 1

    def count(name: str) -> int:
        return sum(1 for s in steps for c in s.checks if c.name == name and not c.ok)

    return {
        "case_runs_passed": sum(r.ok for r in runs),
        "case_runs": len(runs),
        "by_category": {k: {"passed": v[0], "runs": v[1]} for k, v in by_cat.items()},
        "same_answer_groups_passed": sum(g["ok"] for g in groups),
        "same_answer_groups": len(groups),
        "questions": len(steps),
        "model_text_used": sum(s.answer["narrative_source"] == "model" for s in steps),
        "no_tool_refusals": sum(1 for s in steps for c in s.checks if c.name == NO_TOOL_CHECK),
        "number_guard_failures": count("number guard"),
        "scope_check_failures": count("scope check"),
        "leak_check_failures": count("leak check"),
        "followup_check_failures": count("follow-up check"),
        "provider_errors": count("no provider error"),
        "provider_retries": sum(len(s.provider_retries) for s in steps),
        "questions_retried": sum(bool(s.provider_retries) for s in steps),
        "latency_ms": {"mean": int(statistics.mean(lat)) if lat else 0, "p50": lat[len(lat) // 2] if lat else 0, "p95": lat[int(len(lat) * 0.95) - 1] if lat else 0, "max": lat[-1] if lat else 0},
        "cost_usd": round(sum(costs), 4) if costs else None,
        "cost_per_question_usd": round(sum(costs) / len(costs), 5) if costs else None,
    }


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|")


def write_results(
    out_dir: Path, model: str, meta: dict[str, Any], cases: list[dict[str, Any]], runs: list[CaseRun], groups: list[dict[str, Any]],
    label: str | None = None,
) -> tuple[Path, Path]:
    """D40: evals/results/<date>-<model>[-<label>].md and .jsonl (a numeric suffix if taken); the
    label names a question set other than the main one, for example "holdout" (D42)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"{meta['date']}-{model}" + (f"-{label}" if label else "")
    stem = base
    n = 1
    while (out_dir / f"{stem}.md").exists() or (out_dir / f"{stem}.jsonl").exists():
        n += 1
        stem = f"{base}-{n}"
    md_path, jl_path = out_dir / f"{stem}.md", out_dir / f"{stem}.jsonl"
    tot = totals(runs, groups)

    with jl_path.open("w") as f:
        f.write(json.dumps({"type": "run", **meta, "totals": tot, "same_answer": groups}, sort_keys=True) + "\n")
        for r in runs:
            for i, s in enumerate(r.steps, start=1):
                f.write(
                    json.dumps(
                        {
                            "type": "step", "case": r.case_id, "category": r.category, "run": r.run, "step": i,
                            "question": s.question, "tool_calls": s.tool_calls, "main_query": s.answer["query"],
                            "changed": s.answer["changed"], "refused": s.answer["refused"],
                            "refusal_reason": s.answer["refusal_reason"], "evidence_attached": s.answer["evidence_attached"],
                            "result_kinds": [x["kind"] for x in s.answer["results"]], "answer": s.answer["narrative"],
                            "narrative_source": s.answer["narrative_source"], "guard": s.answer["guard"],
                            "notices": s.answer["notices"],
                            "checks": [{"name": c.name, "pass": c.ok, "detail": c.detail} for c in s.checks],
                            "pass": s.ok, "latency_ms": s.latency_ms, "model_requests": s.model_requests,
                            "usage": s.usage, "cost_usd": s.cost_usd, "provider_error": s.provider_error,
                            "model_text": s.model_text, "provider_retries": s.provider_retries,
                        },
                        sort_keys=True,
                    )
                    + "\n"
                )

    lines = [
        f"# Live eval: {model}, {meta['date']}",
        "",
        f"- Model: `{model}` via `{meta['provider']}`, reasoning effort `{meta['reasoning_effort']}`",
        f"- Snapshot `{meta['snapshot_id']}` (data as of {meta['data_as_of']}), config `{meta['config_version']}`, git `{meta['git_commit']}`",
        f"- Questions file `{meta['questions']}` (SHA-256 `{meta['questions_sha256']}`): {len(cases)} cases, "
        f"{meta['repeat']} run(s) each, {tot['questions']} questions",
        f"- Started {meta['started_utc']}, finished {meta['finished_utc']}",
        f"- Prices (USD per million tokens): {json.dumps(meta['price'])}; output tokens include reasoning tokens",
        "",
        "## Summary",
        "",
        f"- Case runs passed: **{_pct(tot['case_runs_passed'], tot['case_runs'])}**; same-answer groups: "
        f"{tot['same_answer_groups_passed']}/{tot['same_answer_groups']}",
        "- By category: " + "; ".join(f"{k} {_pct(v['passed'], v['runs'])}" for k, v in tot["by_category"].items()),
        f"- Model text shown in {tot['model_text_used']} of {tot['questions']} answers (the rest: fixed refusal or template); "
        f"number guard failures {tot['number_guard_failures']}, scope check {tot['scope_check_failures']}, "
        f"leak check {tot['leak_check_failures']}, "
        f"follow-up check {tot['followup_check_failures']}, provider errors {tot['provider_errors']}, "
        f"provider retries {tot['provider_retries']} (D45, D57: timeout, lost connection, 429 or 5xx); "
        f"refusals given by the scope reply (no_tool, off_topic or manipulation steps only): {tot['no_tool_refusals']}",
        f"- Latency per question: mean {tot['latency_ms']['mean'] / 1000:.1f} s, p50 {tot['latency_ms']['p50'] / 1000:.1f} s, "
        f"p95 {tot['latency_ms']['p95'] / 1000:.1f} s, max {tot['latency_ms']['max'] / 1000:.1f} s",
        f"- Cost: ${tot['cost_usd']} in total, ${tot['cost_per_question_usd']} per question" if tot["cost_usd"] is not None else "- Cost: no price for this model",
        "",
        summary_table(cases, runs, groups),
        "",
        "## Questions and answers",
    ]
    for r in runs:
        lines += ["", f"### {r.case_id} (run {r.run}): {'PASS' if r.ok else 'FAIL'}"]
        for i, s in enumerate(r.steps, start=1):
            a = s.answer
            lines += ["", f"**Q{i}:** {s.question}", ""]
            lines.append("Tool calls:")
            for t in s.tool_calls or [{"name": "(none)", "input": {}, "validation": "", "result": ""}]:
                by = " (by the server, D36)" if t.get("by") == "server" else ""
                lines.append(f"- `{t['name']}` `{json.dumps(t['input'], sort_keys=True)}`{by}: {t['validation']}; {t['result']}")
            lines += [
                "",
                f"Main query: `{json.dumps(a['query'], sort_keys=True)}`; changed: {a['changed'] or '-'}; "
                f"refused: {a['refusal_reason'] or 'no'}; evidence attached: {a['evidence_attached']}",
                "",
                f"Answer ({a['narrative_source']}):",
                "",
            ]
            lines += [f"> {line}" if line else ">" for line in a["narrative"].split("\n")]
            if s.model_text and s.model_text != a["narrative"]:
                lines += ["", "Model text not shown to the analyst (replaced by the guard, or a refusal):", ""]
                lines += [f"> {line}" if line else ">" for line in s.model_text.split("\n")]
            if s.provider_retries:
                lines += ["", f"Retried after: {', '.join(s.provider_retries)} (D45, D57)"]
            if s.provider_error:
                lines += ["", f"Provider error: {s.provider_error}"]
            g = a["guard"]
            lines += [
                "",
                f"Guard: {g['numbers_checked']} numbers checked, failed {g['failed_numbers'] or 'none'}, replaced {g['replaced']}, "
                f"scope check {g.get('scope_check')}, leak check {g.get('leak_check')}, follow-up check {g.get('followup_check')}",
                "",
                "Checks: " + "; ".join(f"{'PASS' if c.ok else 'FAIL'} {c.name}" + (f" ({_md_escape(c.detail)})" if c.detail and not c.ok else "") for c in s.checks),
                "",
                f"Latency {s.latency_ms / 1000:.1f} s, {s.model_requests} model requests, tokens {s.usage['input_tokens']} in "
                f"({s.usage['cached_tokens']} cached) / {s.usage['output_tokens']} out ({s.usage['reasoning_tokens']} reasoning)"
                + (f", cost ${s.cost_usd:.4f}" if s.cost_usd is not None else ""),
            ]
    md_path.write_text("\n".join(lines) + "\n")
    return md_path, jl_path


def run_meta(cfg: Config, snapshot: Snapshot, model: str, questions: Path, repeat: int, price: dict | None, git_commit: str) -> dict[str, Any]:
    import hashlib

    now = datetime.now(UTC)
    return {
        "questions_sha256": hashlib.sha256(questions.read_bytes()).hexdigest(),
        "date": now.strftime("%Y-%m-%d"),
        "started_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": model,
        "provider": cfg.settings.llm.provider,
        "reasoning_effort": cfg.settings.llm.reasoning_effort,
        "snapshot_id": snapshot.snapshot_id,
        "data_as_of": snapshot.data_as_of,
        "config_version": cfg.version,
        "questions": str(questions),
        "repeat": repeat,
        "price": price,
        "git_commit": git_commit,
    }
