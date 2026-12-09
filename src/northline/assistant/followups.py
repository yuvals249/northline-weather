"""D59: the "Ask next" questions under an answer, decided by one rule on the server for every answer.

The page shows `Answer.follow_ups` as buttons and computes nothing itself; the narrative never
lists them (said once, D54). A suggestion is offered only if asking it would change the answer:
- "Why is <hub> first?": the main ranking ranked at least one hub.
- "Without heat?": an all-hazards ranking that weights heat and at least one other measure.
- "Only last winter?": a winter ranking over the history window.
- "<Midwest> only?": a ranking with no region whose hubs include both Midwest and other hubs;
  "All hubs?": a region ranking whose hubs are not every hub.
A question with nothing to look up (D58) reuses the previous answer's follow-ups, or the empty
page's example questions if it had none or there was no previous answer.
"""

from __future__ import annotations

from typing import Any

from northline.config import Config

# The empty page's examples: Dana's questions from the fixed live eval set (evals/live/questions.toml,
# dana-1 to dana-5), never one from the held-out set. app.js EXAMPLES must equal this list
# (tests/contract/test_ui.py checks it).
EXAMPLE_QUESTIONS = (
    "Which Midwest hubs get hit worst in winter?",
    "Miami vs Houston for hurricanes and flooding",
    "How many snow days did Denver have last year?",
    "Why does Dallas keep showing up so high?",
    "Which hubs carry the most weather risk overall?",
)
FOCUS_REGION = "midwest"  # Northline's focus (Ofek, 2026-12-08)


def from_results(cfg: Config, results: list[dict[str, Any]]) -> list[str]:
    """Follow-ups for an answer, from its first ranking; none for any other answer."""
    ranking = next((r["data"] for r in results if r["kind"] == "ranking"), None)
    if ranking is None:
        return []
    q, rows, out = ranking["query"], ranking["rows"], []
    if rows:
        out.append(f"Why is {rows[0]['hub_name']} first?")
    weighted = {m["id"] for m in ranking["parameters_used"]["measures"] if m.get("weight")}
    heat = {m.id for m in cfg.measures if m.hazard == "heat"}
    if q.get("hazard_group") == "all" and weighted & heat and weighted - heat:
        out.append("Without heat?")
    if q.get("hazard_group") == "winter" and (q.get("window") or "history") == "history":
        out.append("Only last winter?")
    view = set(q.get("hubs") or [])
    focus = next((r for r in cfg.regions if r.id == FOCUS_REGION), None)
    if q.get("region"):
        if view != {h.id for h in cfg.hubs}:
            out.append("All hubs?")
    elif focus and view & set(focus.hubs) and view - set(focus.hubs):
        out.append(f"{focus.name} only?")
    return out


def for_vague(previous: list[str] | None) -> list[str]:
    """D58 and D59: the previous answer's follow-ups if it had any, else the example questions."""
    return list(previous) if previous else list(EXAMPLE_QUESTIONS)
