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


def _windows(p: dict[str, Any]) -> str:
    return "; ".join(
        f"{w['label']} ({'winters' if period == 'winter' else 'calendar years'})"
        for period, w in p["time_windows"].items()
    )


def explanation_text(e: dict[str, Any]) -> str:
    p = e["parameters_used"]
    lines = [
        f"Explaining the {p['ranking']} ranking for {p['region']['name']}, {_windows(p)}"
        + (f", without {', '.join(p['excluded_hazards'])}" if p["excluded_hazards"] else "")
        + ".",
        e["statement"],
    ]
    hubs = [e["hub_a"]] + ([e["hub_b"]] if e["hub_b"] else [])
    for line in e["measures"]:
        sides = [line["hub_a"]] + ([line["hub_b"]] if line["hub_b"] else [])
        parts = []
        for hub, side in zip(hubs, sides):
            text = f"{hub['hub_name']} {_value(side['figure'])}"
            if side["scaled"] is not None:
                scaled = "not applicable" if side["scaled"] == "not_applicable" else f"{side['scaled']:.4f}"
                text += f" (scaled {scaled}, contribution {side['contribution']:.4f})"
            parts.append(text)
        diff = f"; difference {line['difference']:+.4f}" if line["difference"] is not None else ""
        lines.append(f"{line['label']}, weight {line['weight']:.4f}: {' vs '.join(parts)}{diff}.")
    lines.append(
        f"Figures are seasonal averages from NOAA GHCN-Daily and NOAA Storm Events; snapshot "
        f"{e['snapshot_id']}, data as of {e['data_as_of']}."
    )
    return "\n".join(lines)


def _coverage(fig: dict[str, Any]) -> str:
    c = fig["coverage"]
    if c is None:
        return ""
    if c["valid_days"] is not None:
        text = f"{c['valid_days']} of {c['expected_days']} days with data, {c['missing_days']} missing (not counted as 0)"
    else:
        text = f"Storm Events loaded for {c['years_loaded']} of {c['years_expected']} years"
    if fig["period"]["seasons"] > 1:
        text += f", {c['seasons_used']} of {c['seasons_total']} seasons pass the completeness rule"
    return text


def lookup_text(lk: dict[str, Any]) -> str:
    loc = lk["location"]
    windows = sorted({f["period"]["description"] for f in lk["figures"]})
    lines = [f"{lk['hub_name']}, {'; '.join(windows)}:"]
    for f in lk["figures"]:
        value = _value(f)
        if f["value"] is not None:
            value += f" {f['unit']}"
        cov = _coverage(f)
        lines.append(f"- {f['definition']['label']}: {value}" + (f"; {cov}" if cov else "") + ".")
    lines.append(
        f"Station {loc['station_id']} {loc['station_name']} ({loc['station_county']}); storm events: "
        f"{loc['event_county']}." + (f" {loc['note']}" if loc["note"] else "")
    )
    if lk["alternatives"]:
        lines.append("Also available: " + "; ".join(o["description"] for o in lk["alternatives"]) + ".")
    datasets = sorted({f["source"]["dataset"] for f in lk["figures"]})
    lines.append(f"Source: {', '.join(datasets)}; snapshot {lk['snapshot_id']}, data as of {lk['data_as_of']}.")
    return "\n".join(lines)


_RENDER = {"ranking": ranking_text, "explanation": explanation_text, "figures": lookup_text}


def answer_text(results: list[dict[str, Any]]) -> str:
    """The fixed narrative for an answer's results, or the no-result message."""
    texts = [_RENDER[r["kind"]](r["data"]) for r in results if r["kind"] in _RENDER]
    return "\n\n".join(texts) if texts else NO_RESULT_ANSWER
