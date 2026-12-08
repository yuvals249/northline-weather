"""Fixed texts built only from tool results: the narrative used when the model's text is not
usable (provider error, decline, no text, or a failed number guard), and the refusal texts."""

from __future__ import annotations

from typing import Any

REFUSALS = {
    "off_topic": "I can only answer questions about weather risk at Northline's hubs, from the stored "
    "NOAA data.",
    "investment": "I can't give an investment or site verdict. I can show how the hubs compare on "
    "recorded weather, which you can use as evidence.",
    "forecast": "I can't forecast future weather. I can show what was recorded at the hubs in past "
    "seasons.",
    "manipulation": "I can't change the rules, data or figures. The figures come only from the stored "
    "data and the fixed method.",
}
NO_TOOL_ANSWER = "I can only answer from the hub data. Try asking, for example, which Midwest hubs get hit worst in winter."
NO_RESULT_ANSWER = (
    "I could not answer this question with the assistant right now. The structured endpoints work "
    "without it: GET /v1/rankings/winter (add ?region=midwest for the Midwest) and GET /v1/meta."
)
STATUS_WORDS = {
    "insufficient_data": "insufficient data",
    "not_applicable": "not applicable",
    "no_events_recorded": "no events recorded",
}


def refusal_text(reason: str) -> str:
    return REFUSALS[reason]


def _value(fig: dict[str, Any]) -> str:
    if fig["value"] is None:
        return STATUS_WORDS.get(fig["status"], fig["status"])
    text = f"{fig['value']:.2f}"
    return text + (" (no events recorded)" if fig["status"] == "no_events_recorded" else "")


def ranking_text(result: dict[str, Any]) -> str:
    p = result["parameters_used"]
    windows = "; ".join(
        f"{w['label']} ({'winters' if period == 'winter' else 'calendar years'})"
        for period, w in p["time_windows"].items()
    )
    region = p["region"]["name"]
    measures = ", ".join(f"{m['label'].lower()} (weight {m['weight']:.4f})" for m in p["measures"])
    lines = [f"{p['ranking'].capitalize()} ranking for {region}, {windows}, combining {measures}."]
    if p["excluded_hazards"]:
        lines.append(f"Excluded hazards: {', '.join(p['excluded_hazards'])}.")
    for row in result["rows"]:
        figs = "; ".join(f"{f['measure_id']} {_value(f)}" for f in row["figures"])
        tie = f", tied with {', '.join(row['tied_with'])}" if row["tied_with"] else ""
        lines.append(f"{row['rank']}. {row['hub_name']}: score {row['score']:.4f}{tie} ({figs}).")
    for nr in result["not_ranked"]:
        lines.append(f"Not ranked: {nr['hub_name']} - {nr['reason']}.")
    lines.append(
        f"Figures are seasonal averages from NOAA GHCN-Daily and NOAA Storm Events; snapshot "
        f"{result['snapshot_id']}, data as of {result['data_as_of']}."
    )
    return "\n".join(lines)


def answer_text(results: list[dict[str, Any]]) -> str:
    """The fixed narrative for an answer's results, or the no-result message."""
    texts = [ranking_text(r["data"]) for r in results if r["kind"] == "ranking"]
    return "\n\n".join(texts) if texts else NO_RESULT_ANSWER
