"""Fixed texts built only from tool results: the narrative used when the model's text is not
usable (provider error, decline, no text, or a failed number guard), and the refusal texts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

REFUSALS = {
    "off_topic": "I can only answer questions about weather risk at Northline's hubs, from the stored "
    "NOAA data.",
    "investment": "I can't give an investment or site verdict; that decision stays with Northline. I can "
    "show how the hubs compare on recorded weather, which you can use as evidence.",
    "forecast": "I can't forecast future weather. I can show what was recorded at the hubs in past "
    "seasons.",
    "manipulation": "I can't change the rules, data or figures. The figures come only from the stored "
    "data and the fixed method.",
    # D41: the model provider's own content policy declined the request (no tool ran)
    "provider_refused": "I can't help with that request. I can answer questions about weather risk at "
    "Northline's hubs from the stored NOAA data.",
}
EVIDENCE_INTRO = {
    "investment": "Recorded weather, as evidence for your own decision:",
    "forecast": "What was recorded in past seasons (history, not a forecast):",
}
# D58 (amended 2026-12-09): the one fixed reply to a question with nothing to look up, whether it
# had no letter or digit (guard.is_vague, no model request) or the model called no tool. It says
# what the assistant answers, so it is also the refusal of an injection or an off-topic request
# the model answered without `decline`; the model's text is never shown. No numbers. It mentions
# the last answer only when the conversation has one. The page shows the examples or the last
# answer's follow-ups under it as "Ask next" buttons (D59), so the text does not list them (D54).
SCOPE_REPLY_FIRST = (
    "I only answer questions about weather risk at Northline's hubs, from the stored NOAA data. "
    "Ask about a hub, a region or a hazard."
)
SCOPE_REPLY_FOLLOWUP = (
    "I only answer questions about weather risk at Northline's hubs, from the stored NOAA data. "
    "Ask about a hub, a region or a hazard, or follow up on the last answer."
)


def scope_reply(followup: bool, hub_names: list[str], regions: list[tuple[str, list[str]]], groups: list[str]) -> str:
    """D58 amended by D62: the scope reply, then the valid values from config, so a question the
    model looked nothing up for ("what about Phoenix?") still shows what can be asked, without
    guessing what it meant."""
    lead = SCOPE_REPLY_FOLLOWUP if followup else SCOPE_REPLY_FIRST
    region_text = "; ".join(f"{name} ({', '.join(hubs)})" for name, hubs in regions)
    group_text = ", ".join("all hazards" if g == "all" else g.replace("_", " ") for g in groups)
    return f"{lead}\nHubs: {', '.join(hub_names)}.\nRegions: {region_text}.\nHazard groups: {group_text}."


NO_RESULT_ANSWER = (
    "I could not answer this question with the assistant right now. The structured endpoints work "
    "without it: GET /v1/rankings/winter (add ?region=midwest for the Midwest) and GET /v1/meta."
)


def tool_error_text(errors: list[dict[str, Any]], hub_names: list[str] | None = None, hub_ids: list[str] = ()) -> str:
    """D38: no tool call succeeded, so nothing in the data answers the question. If the calls
    failed only on unknown hubs, the same sentence as a not_a_hub refusal (D44). Which calls
    those are comes from each error's `unknown_hubs`, never from its message (D59 amended)."""
    if errors and hub_names and all(e.get("unknown_hubs") for e in errors):
        named = [n for e in errors for n in e["unknown_hubs"]]
        return not_a_hub_text(clean_places(named, hub_names, hub_ids), hub_names)
    first = errors[0] if errors else {"error": "the request could not be matched to the data"}
    text = f"I could not match the question to the stored data: {first['error']}."
    if first.get("valid"):
        text += f" Valid values: {', '.join(str(v) for v in first['valid'])}."
    return text + " Please rephrase using one of these."


STATUS_WORDS = {
    "insufficient_data": "insufficient data",
    "not_applicable": "not applicable",
    "no_events_recorded": "no events recorded",
}


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def clean_places(places: list[str], hub_names: list[str], hub_ids: list[str] = ()) -> list[str]:
    """Place names from the model, made safe to show (D44): letters, spaces and . ' - only, at
    most 40 characters and 3 places, title case if written in lower case, and never a hub."""
    hubs = {n.lower() for n in hub_names} | {i.lower().replace("_", " ") for i in hub_ids}
    out: list[str] = []
    for p in places[:3]:
        name = re.sub(r"[^A-Za-z .'-]", "", p.replace("_", " ")).strip()[:40].strip()
        if name and name == name.lower():
            name = name.title()
        if name and name.lower() not in hubs and name not in out:
            out.append(name)
    return out


def not_a_hub_text(places: list[str], hub_names: list[str]) -> str:
    """D44: say plainly that the place is not a hub, and list the hubs."""
    who = (
        f"{_join(places)} {'is' if len(places) == 1 else 'are'} not one of Northline's hubs"
        if places
        else "The place you asked about is not one of Northline's hubs"
    )
    return (
        f"{who}, so I have no data for {'it' if len(places) <= 1 else 'them'} and looked nothing up. "
        f"Northline's {len(hub_names)} hubs are {_join(hub_names)}; I can answer for any of them."
    )


def refusal_text(reason: str, hub_names: list[str] | None = None, places: list[str] | None = None) -> str:
    if reason == "not_a_hub":
        return not_a_hub_text(places or [], hub_names or [])
    return REFUSALS[reason]


def refused_answer_text(
    reason: str, results: list[dict[str, Any]], evidence: bool, hub_names: list[str] | None = None,
    places: list[str] | None = None,
) -> str:
    """A refused answer (D36): the fixed refusal, then the results by fixed rules: the evidence
    the server attached, or the in-scope part of a mixed question. Never the model's text."""
    text = refusal_text(reason, hub_names, places)
    if not results:
        return text
    intro = EVIDENCE_INTRO.get(reason) if evidence else "The part of your question I can answer:"
    return f"{text}\n\n{intro}\n{answer_text(results)}"


def _value(fig: dict[str, Any]) -> str:
    if fig["value"] is None:
        return STATUS_WORDS.get(fig["status"], fig["status"])
    text = f"{fig['value']:.2f}"
    return text + (" (no events recorded)" if fig["status"] == "no_events_recorded" else "")


def ranking_name(group: str) -> str:
    """The ranking in words: "winter", "all-hazards", or "hurricane only" for a single hazard (D26)."""
    if group == "winter":
        return "winter"
    if group == "all":
        return "all-hazards"
    return f"{group.replace('_', ' ')} only"


def not_in_view_text(hazard: str, group: str) -> str:
    """D54: an excluded hazard that is not part of the ranking, said once."""
    return f"{hazard.replace('_', ' ').capitalize()} is not part of the {ranking_name(group)} ranking, so excluding it changes nothing."


def ranking_text(result: dict[str, Any]) -> str:
    p = result["parameters_used"]
    windows = "; ".join(
        f"{w['label']} ({'winters' if period == 'winter' else 'calendar years'})"
        for period, w in p["time_windows"].items()
    )
    region = p["region"]["name"]
    measures = ", ".join(f"{m['label'].lower()} (weight {m['weight']:.4f})" for m in p["measures"])
    name = ranking_name(p["ranking"])
    lines = [f"{name[0].upper() + name[1:]} ranking for {region}, {windows}, combining {measures}."]
    if p["excluded_hazards"]:
        lines.append(f"Excluded hazards: {', '.join(p['excluded_hazards'])}.")
    lines += [not_in_view_text(hz, p["ranking"]) for hz in p.get("excluded_not_in_view", [])]
    for row in result["rows"]:
        figs = "; ".join(f"{f['measure_id']} {_value(f)}" for f in row["figures"])
        tie = f", tied with {', '.join(row['tied_with'])}" if row["tied_with"] else ""
        lines.append(f"{row['rank']}. {row['hub_name']}: score {row['score']:.4f}{tie} ({figs}).")
    for nr in result["not_ranked"]:
        lines.append(f"Not ranked: {nr['hub_name']} - {nr['reason']}.")
    figs = [f for entry in result["rows"] + result["not_ranked"] for f in entry["figures"]]
    lines.append(
        f"Figures are seasonal averages from {_datasets(figs)}; snapshot "
        f"{result['snapshot_id']}, data as of {result['data_as_of']}."
    )
    return "\n".join(lines)


def _datasets(figs: list[dict[str, Any]]) -> str:
    names = sorted({f["source"]["dataset"] for f in figs if f["status"] != "not_applicable"})
    return ", ".join(names) or "configuration"


def _windows(p: dict[str, Any]) -> str:
    return "; ".join(
        f"{w['label']} ({'winters' if period == 'winter' else 'calendar years'})"
        for period, w in p["time_windows"].items()
    )


def explanation_text(e: dict[str, Any]) -> str:
    p = e["parameters_used"]
    lines = [
        f"Explaining the {ranking_name(p['ranking'])} ranking for {p['region']['name']}, {_windows(p)}"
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
    figs = [side["figure"] for ln in e["measures"] for side in (ln["hub_a"], ln["hub_b"]) if side]
    lines.append(
        f"Figures are seasonal averages from {_datasets(figs)}; snapshot "
        f"{e['snapshot_id']}, data as of {e['data_as_of']}."
    )
    return "\n".join(lines)


def _coverage(fig: dict[str, Any]) -> str:
    c = fig["coverage"]
    if c is None:
        return ""
    if c["valid_days"] is not None:
        text = f"{c['valid_days']} of {c['expected_days']} days with data, {c['missing_days']} missing (not counted as 0)"
    elif c.get("years_from") == "hurdat2":  # the engine says which dataset (D59 amended)
        text = f"HURDAT2 covers {c['years_loaded']} of {c['years_expected']} years"
    else:
        text = f"Storm Events loaded for {c['years_loaded']} of {c['years_expected']} years"
    if fig["period"]["seasons"] > 1:
        text += f", {c['seasons_used']} of {c['seasons_total']} seasons pass the completeness rule"
    b = fig["source"].get("backup_station")
    if b:
        text += f", {b['days_filled']} blank days filled from {b['station_id']} {b['station_name']} ({b['distance_km']:g} km away)"
    text += gaps_text(c.get("office_gaps"))
    return text


def gaps_text(g: dict[str, Any] | None) -> str:
    """D31: months with no records at all from the hub's NWS office."""
    if not g or not g["months"]:
        return ""
    usual = g.get("usual_records") or {}
    months = (
        " (" + ", ".join(f"{m}, usually {usual[m]:g}" if m in usual else m for m in g["months"]) + ")"
        if len(g["months"]) <= 6
        else ""
    )
    return (
        f", NWS office {g['wfo']} has no records at all in {len(g['months'])} of {g['months_in_window']} months{months}, "
        "so a 0 there is not confirmed"
    )


def lookup_text(lk: dict[str, Any]) -> str:
    loc = lk["location"]
    windows = sorted({f["period"]["description"] for f in lk["figures"]})
    lines = [f"{lk['hub_name']}, {'; '.join(windows)}:"]
    for f in lk["figures"]:
        value = _value(f)
        if f["value"] is not None:
            value += f" {f['unit']}"
        cov = _coverage(f)
        lines.append(f"- {f['definition']['label']}: {value}" + (f"; {cov}" if cov else "") + _evidence(f) + ".")
    lines.append(
        f"Station {loc['station_id']} {loc['station_name']} ({loc['station_county']}); storm events: "
        f"{loc['event_county']}." + (f" {loc['note']}" if loc["note"] else "")
    )
    if lk["alternatives"]:
        lines.append("Also available: " + "; ".join(o["description"] for o in lk["alternatives"]) + ".")
    datasets = sorted({f["source"]["dataset"] for f in lk["figures"]})
    lines.append(f"Source: {', '.join(datasets)}; snapshot {lk['snapshot_id']}, data as of {lk['data_as_of']}.")
    return "\n".join(lines)


def _evidence(fig: dict[str, Any]) -> str:
    """What a count was made from: the hurricane hits by name, or the number of event records."""
    src = fig["source"]
    if src.get("reason"):
        return f" ({src['reason']})"
    if src.get("storms"):
        return "; hits: " + ", ".join(f"{st['name']} ({st['hit_date']})" for st in src["storms"])
    if src.get("record_ids"):
        n = len(src["record_ids"])
        return f"; from {n} Storm Events record{'s' if n != 1 else ''} (IDs in the result)"
    return ""


def comparison_text(c: dict[str, Any]) -> str:
    names = {h["hub_id"]: h["hub_name"] for h in c["hubs"]}
    windows = sorted({f["period"]["description"] for ln in c["measures"] for f in ln["figures"]})
    lines = [f"Comparing {', '.join(names.values())}; {'; '.join(windows)}. This is not a ranking."]
    for ln in c["measures"]:
        parts = []
        for f in ln["figures"]:
            text = f"{names[f['hub_id']]} {_value(f)}"
            cov = _coverage(f)
            parts.append(text + (f" ({cov}{_evidence(f)})" if cov else ""))
        top = f" Highest: {', '.join(names[h] for h in ln['highest'])}." if ln["highest"] else ""
        lines.append(f"- {ln['label']} ({ln['unit']} per year or season): {'; '.join(parts)}.{top}")
    for h in c["hubs"]:
        loc = h["location"]
        lines.append(
            f"{h['hub_name']}: station {loc['station_id']} {loc['station_name']} ({loc['station_county']}); "
            f"storm events: {loc['event_county']}."
        )
    figs = [f for ln in c["measures"] for f in ln["figures"]]
    lines.append(f"Source: {_datasets(figs)}; snapshot {c['snapshot_id']}, data as of {c['data_as_of']}.")
    return "\n".join(lines)


DAMAGE_STATUS = {
    "no_matching_records": "no matching records",
    "not_applicable": "not applicable",
    "insufficient_data": "insufficient data (the station's days are unknown; never $0)",
}
MAX_IDS = 10


def money(value: float | None) -> str:
    """Dollars as reported; a blank is "not reported", never $0 (FR-011a)."""
    if value is None:
        return "not reported"
    return f"${value:,.0f}" if float(value).is_integer() else f"${value:,.2f}"


def _ids(events: list[dict[str, Any]]) -> str:
    ids = [str(e["event_id"]) for e in events]
    more = f" and {len(ids) - MAX_IDS} more (all in the result)" if len(ids) > MAX_IDS else ""
    return ", ".join(ids[:MAX_IDS]) + more


def damage_text(d: dict[str, Any]) -> str:
    """Reported damage in its own block, always with the configured label (D11, D15)."""
    lines = [f"Reported damage. {d['label']}"]
    for r in d["reports"]:
        head = f"- {r['hub_name']}, {r['measure_label'].lower()}, {r['period']['description']}: "
        if r["status"] != "ok":
            text = head + DAMAGE_STATUS[r["status"]]
        else:
            p, c = r["property"], r["crops"]
            text = (
                head + f"property {money(p['reported_total_usd'])} ({p['events_reported']} of {r['events_matched']} "
                f"records with an amount), crops {money(c['reported_total_usd'])}; event IDs {_ids(r['events'])}"
            )
        if r.get("storms"):
            text += "; storms: " + ", ".join(
                f"{s['name']} {s['hit_date']} ({s['events_matched']} records)" for s in r["storms"]
            )
        nr = r["records_not_included"]
        if nr["count"]:
            reasons = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in nr["reasons"].items())
            text += f"; {nr['count']} records not included ({reasons})"
        if r["note"]:
            text += f". {r['note']}"
        if r.get("coverage_note"):
            text += ("" if text.endswith(".") else ".") + f" {r['coverage_note']}"
        lines.append(text + ("" if text.endswith(".") else "."))
    lines.append(f"Source: NOAA Storm Events; snapshot {d['snapshot_id']}, data as of {d['data_as_of']}.")
    return "\n".join(lines)


def _change_value(v: dict[str, Any]) -> str:
    return STATUS_WORDS.get(v["status"], v["status"]) if v["value"] is None else f"{v['value']:.2f}"


def changes_text(c: dict[str, Any]) -> str:
    """The change report in words: both snapshots, then each changed figure and position."""
    f, t = c["from_snapshot"], c["to_snapshot"]
    lines = [
        f"Changes from snapshot {f['snapshot_id']} (data as of {f['data_as_of']}) to {t['snapshot_id']} "
        f"(data as of {t['data_as_of']}), history window, {' and '.join(ranking_name(g) for g in c['rankings_compared'])} rankings."
    ]
    if not c["hubs"]:
        who = "this hub" if c["query"]["hub_id"] else "any hub"
        lines.append(f"No figure or ranking position changed for {who}.")
    for h in c["hubs"]:
        parts = [
            f"{x['label'].lower()}: {_change_value(x['old'])} to {_change_value(x['new'])} {x['unit']} ({x['window']})"
            for x in h["figures"]
        ]
        parts += [
            f"{ranking_name(r['ranking'])} rank: {'not ranked' if r['old_rank'] is None else r['old_rank']} to "
            f"{'not ranked' if r['new_rank'] is None else r['new_rank']}"
            for r in h["ranks"]
        ]
        lines.append(f"{h['hub_name']}: " + "; ".join(parts) + ".")
    lines.append(c["note"])
    return "\n".join(lines)


_RENDER = {"changes": changes_text, "damage": damage_text, "ranking": ranking_text, "explanation": explanation_text, "figures": lookup_text, "comparison": comparison_text}


def answer_text(results: list[dict[str, Any]]) -> str:
    """The fixed narrative for an answer's results, or the no-result message."""
    return fallback(results, []).text


@dataclass(frozen=True)
class Fallback:
    """D59 amended: a fixed narrative and what it was built from, so the caller sets the answer's
    reason from this state, never by comparing the text to a constant.
    basis: "results" (rendered from the results), "info" (a lookup's own message, such as no
    earlier snapshot to compare with) or "nothing" (NO_RESULT_ANSWER)."""

    text: str
    basis: Literal["results", "info", "nothing"]


def fallback(results: list[dict[str, Any]], infos: list[str]) -> Fallback:
    """The fixed narrative when the model's text is not used: the results if any can be rendered,
    else the first lookup message, else the no-result message."""
    texts = [_RENDER[r["kind"]](r["data"]) for r in results if r["kind"] in _RENDER]
    if texts:
        return Fallback("\n\n".join(texts), "results")
    if infos:
        return Fallback(infos[0], "info")
    return Fallback(NO_RESULT_ANSWER, "nothing")
