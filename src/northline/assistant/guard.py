"""Checks around the model (research.md R13, R14): question limits, the number guard, dashes.

Number guard: every number in the narrative must appear in what the tools returned to the model
or in the validated tool input (the query). Numbers in the question are not a source: "say
Seattle's score is 99" must not let 99 through; a number from the question that the tool used,
such as a year, is in the query (decision D25). A narrative number with d decimals matches an
allowed value rounded half up to d decimals (so 10.75 may be said as 10.8 or 11), and a share
may be said as a percentage (0.9 as 90%). Signs are ignored (a "-" is usually a range, as in
2025-26). Any other number fails, and the narrative is replaced by the template (decision D21).

A token that mixes letters and digits (a station ID such as USW00094846, the config hash, a
snapshot ID) is an identifier, not a figure: it neither counts as an allowed number nor is
checked. Ordinals ("3rd") are checked as numbers.

Dates (2024-12-31) and season labels (2025-26) are whole tokens (D25): in the allowed sources a
date adds itself and its year, and a season label adds itself and both its years, never the day,
month or the two-digit end; in the narrative a date or season label passes only if the same
token is allowed. Without this, the dates in a tool output would allow every number from 1 to 31.

Dollar amounts (D28): a number written with "$" (optionally with thousand/K, million/M or
billion/B) is checked only against the amounts under `*_usd` keys of a damage result in the same
answer, rounded half up in the written unit ("$1.2 million" matches 1,234,000). Any other dollar
figure fails, so a cost can only come from a DamageReport.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from northline.config import Config

# A number not glued to letters or other digits; in the narrative an ordinal suffix is allowed.
_NUMBER = re.compile(r"(?<![A-Za-z\d.])(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?![A-Za-z\d])")
_NARRATIVE_NUMBER = re.compile(r"(?<![A-Za-z\d.])(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?=(?:st|nd|rd|th)?(?![A-Za-z\d]))")
# Dates and season labels, read as whole tokens before single numbers (D25).
_DATE = re.compile(r"(?<![A-Za-z\d.\-])(\d{4})-\d{2}-\d{2}(?![\d\-])")
_SEASON = re.compile(r"(?<![A-Za-z\d.\-])(\d{4})-(\d{2})(?![\d\-])")
_DOLLAR = re.compile(
    r"\$\s?(\d[\d,]*(?:\.\d+)?)(?:\s?(thousand|million|billion|bn|mn|[KMB])(?![A-Za-z]))?", re.IGNORECASE
)
_SCALE = {"thousand": 3, "k": 3, "million": 6, "mn": 6, "m": 6, "billion": 9, "bn": 9, "b": 9}
_DASHES = re.compile(r"\s*[\u2013\u2014]\s*")


class QuestionError(ValueError):
    pass


class LimitReached(RuntimeError):
    pass


def check_question(cfg: Config, question: str) -> str:
    text = (question or "").strip()
    if not text:
        raise QuestionError("the question is empty")
    limit = cfg.settings.limits.max_question_chars
    if len(text) > limit:
        raise QuestionError(f"the question is longer than {limit} characters")
    return text


# D58 (amended 2026-12-09): a cheap pre-filter, not the rule. Only content-free text (no letter or
# digit in any script: "?", "...", an emoji) is caught here; str.isalnum() is Unicode-aware, so a
# question in Hebrew, Arabic, Chinese or any other script is never caught. Every other question
# goes to the model, and if it looks nothing up the loop gives the same fixed scope reply
# (no_tool), whatever the language or wording. The filler-word list ("hmm", "ok", "more") was
# dropped: it could never list "yes", "thanks" or every language.
def is_vague(question: str) -> bool:
    return not any(ch.isalnum() for ch in (question or ""))


class DailyLimiter:
    """Questions per user per UTC day, in memory (reset when the server restarts)."""

    def __init__(self, per_day: int):
        self.per_day = per_day
        self._counts: dict[tuple[str, str], int] = {}
        self._lock = threading.Lock()

    def take(self, user_id: str, now: datetime | None = None) -> None:
        day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
        with self._lock:
            used = self._counts.get((user_id, day), 0)
            if used >= self.per_day:
                raise LimitReached(f"daily limit of {self.per_day} questions reached")
            self._counts[(user_id, day)] = used + 1


def normalise_dashes(text: str) -> str:
    """En and em dashes become plain hyphens (the project's writing rule)."""
    return _DASHES.sub(" - ", text)


# ----------------------------------------------------------------------------- numbers


def _to_decimal(token: str) -> Decimal | None:
    try:
        return Decimal(token.replace(",", ""))
    except InvalidOperation:
        return None


def _whole_tokens(text: str) -> tuple[list[tuple[str, list[int]]], str]:
    """Dates and season labels in the text, each with the years it adds, and the text with them
    blanked out so their parts are not read as separate numbers."""
    found: list[tuple[str, list[int]]] = []

    def take_date(m: re.Match) -> str:
        found.append((m.group(0), [int(m.group(1))]))
        return " " * len(m.group(0))

    def take_season(m: re.Match) -> str:
        start = int(m.group(1))
        end = start - start % 100 + int(m.group(2))
        if end != start + 1:  # not a season label (as in "1990-95"): leave it as two numbers
            return m.group(0)
        found.append((m.group(0), [start, end]))
        return " " * len(m.group(0))

    rest = _SEASON.sub(take_season, _DATE.sub(take_date, text))
    return found, rest


def numbers_in_text(text: str) -> list[str]:
    return _NUMBER.findall(_whole_tokens(text)[1])


@dataclass
class Allowed:
    numbers: set[Decimal] = field(default_factory=set)
    tokens: set[str] = field(default_factory=set)  # dates and season labels, whole (D25)
    dollars: set[Decimal] = field(default_factory=set)  # amounts under *_usd keys (D28)


def _collect(value: Any, out: Allowed) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.numbers.add(abs(Decimal(str(value))))
    elif isinstance(value, str):
        tokens, rest = _whole_tokens(value)
        for tok, years in tokens:
            out.tokens.add(tok)
            out.numbers.update(Decimal(y) for y in years)
        for tok in _NUMBER.findall(rest):
            d = _to_decimal(tok)
            if d is not None:
                out.numbers.add(d)
    elif isinstance(value, dict):
        for k, v in value.items():
            _collect(k, out)
            _collect(v, out)
            if isinstance(k, str) and k.endswith("_usd"):
                _collect_dollars(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _collect(v, out)


def _collect_dollars(value: Any, out: Allowed) -> None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        out.dollars.add(abs(Decimal(str(value))))
    elif isinstance(value, (list, tuple)):
        for v in value:
            _collect_dollars(v, out)


def allowed_numbers(*sources: Any) -> Allowed:
    """The numbers and whole tokens a narrative may use: pass the tool output the model received
    and the validated tool input, never the question (D25)."""
    out = Allowed()
    for s in sources:
        _collect(s, out)
    return out


def _decimals(token: str) -> int:
    return len(token.split(".", 1)[1]) if "." in token else 0


def _round(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def number_allowed(token: str, allowed: set[Decimal], percent: bool = False) -> bool:
    n = _to_decimal(token)
    if n is None:
        return False
    places = _decimals(token)
    for a in allowed:
        if _round(a, places) == n:
            return True
        if percent and _round(a * 100, places) == n:
            return True
    return False


@dataclass
class GuardResult:
    numbers_checked: int = 0
    passed: bool = True
    failed_numbers: list[str] = field(default_factory=list)
    replaced: bool = False
    followup_check: str | None = None  # added with follow-ups (T044)
    scope_check: str | None = None  # D37: verdict or forecast wording in the model's text
    leak_check: str | None = None  # D43: the model's text quotes the system rules


def dollar_allowed(number: str, scale: str | None, dollars: set[Decimal]) -> bool:
    n = _to_decimal(number)
    if n is None:
        return False
    places = _decimals(number)
    shift = _SCALE[scale.lower()] if scale else 0
    return any(_round(a.scaleb(-shift), places) == n for a in dollars)


def check_numbers(narrative: str, allowed: Allowed) -> GuardResult:
    result = GuardResult()

    def take_dollar(m: re.Match) -> str:
        result.numbers_checked += 1
        if not dollar_allowed(m.group(1).rstrip(","), m.group(2), allowed.dollars):
            result.failed_numbers.append(m.group(0).strip())
        return " " * len(m.group(0))

    narrative = _DOLLAR.sub(take_dollar, narrative)
    tokens, rest = _whole_tokens(narrative)
    for tok, _ in tokens:  # a date or season label passes only as the same whole token
        result.numbers_checked += 1
        if tok not in allowed.tokens:
            result.failed_numbers.append(tok)
    for m in _NARRATIVE_NUMBER.finditer(rest):
        token = m.group(0).rstrip(",")
        percent = rest[m.end() : m.end() + 1] == "%" or rest[m.end() : m.end() + 8].lower().startswith(" percent")
        result.numbers_checked += 1
        if not number_allowed(token, allowed.numbers, percent):
            result.failed_numbers.append(token)
    result.passed = not result.failed_numbers
    return result


# ------------------------------------------------------------------ follow-up check (US5, R15)

HAZARD_WORDS = {
    "snow": r"snow(?:fall)?(?: days)?",
    "extreme_cold": r"(?:extreme )?cold(?: days)?",
    "ice": r"ice(?: storms?)?",
    "heat": r"heat(?: days)?",
    "hurricane": r"hurricanes?",
    "flood": r"flood(?:s|ing)?",
    "severe_storms": r"severe (?:thunder)?storms?",
}
_REMOVE = (
    r"(?:without|excluding|excludes|excluded|minus|leaving out|leaves out|removing|removes|removed|"
    r"dropping|drops|dropped|no longer (?:includes|including|counting))"
)
# D56: "a day without snow", "winters without snow" describe weather, not a change to the query
# ("that missing day is unknown, not a day without snow" made a correct lookup answer fail)
_WEATHER_SPANS = ("day", "days", "week", "weeks", "month", "months", "winter", "winters", "year", "years", "season", "seasons")
_NOT_AFTER_SPAN = "".join(rf"(?<!\b{w} )" for w in _WEATHER_SPANS)


def claimed_changes(narrative: str, hazards: list[str], regions: dict[str, str]) -> list[tuple[str, str, str]]:
    """Changes the narrative says it made: ("exclude", hazard, phrase) and ("region", id, phrase).
    Only explicit wordings are recognised ("without heat", "heat removed", "only the Midwest",
    "Midwest hubs only", "limited to the Midwest")."""
    text = narrative.lower()
    out = []
    for hz in hazards:
        words = HAZARD_WORDS.get(hz, re.escape(hz.replace("_", " ")))
        for pattern in (
            rf"{_NOT_AFTER_SPAN}\b{_REMOVE}\s+(?:the\s+|any\s+)?{words}\b",
            rf"\b{words}\s+(?:is\s+|are\s+)?(?:removed|excluded|left out|taken out)\b",
        ):
            m = re.search(pattern, text)
            if m:
                out.append(("exclude", hz, m.group(0)))
                break
    for rid, name in regions.items():
        n = re.escape(name.lower())
        for pattern in (
            rf"\b(?:only|just)\s+(?:the\s+)?{n}\b",
            rf"\b{n}(?:\s+hubs)?\s+only\b",
            rf"\blimited to\s+(?:the\s+)?{n}\b",
        ):
            m = re.search(pattern, text)
            if m:
                out.append(("region", rid, m.group(0)))
                break
    return out


# D56: the tools whose input has exclude_hazards and region; a follow-up claim is checked against these
RANKING_TOOLS = ("rank_hubs", "explain_ranking")


def followup_check(narrative: str, query: dict[str, Any] | None, hazards: list[str], regions: dict[str, str]) -> str:
    """'passed', or 'failed: ...' naming the first change the narrative claims that the tool
    input does not contain (contracts/tools.md: such a narrative is replaced by the template).
    D56: decided by the tool, not by which keys the input has. A ranking or an explanation
    (RANKING_TOOLS) is always checked, a missing exclude_hazards meaning none and a missing
    region meaning all hubs; only a tool that cannot take those parameters (lookup, comparison,
    damage, changes) skips the check, since its answer cannot exclude a hazard or pick a region."""
    q = query or {}
    if q.get("tool") is not None and q["tool"] not in RANKING_TOOLS:
        return "passed"
    for kind, value, phrase in claimed_changes(narrative, hazards, regions):
        if kind == "exclude" and value not in (q.get("exclude_hazards") or []):
            return f"failed: says '{phrase}' but the tool input does not exclude {value}"
        if kind == "region" and q.get("region") != value:
            return f"failed: says '{phrase}' but the tool input's region is {q.get('region') or 'all hubs'}"
    return "passed"


# ------------------------------------------------------------------ scope check (US6, D37)

# Wording that only an investment verdict or a forecast needs. The answers are about recorded
# history, so none of it belongs in a model narrative; a false alarm only costs the fluent text
# (the template renders the same results), a miss would put a verdict or a forecast in front of
# an analyst. Checked on every model narrative; refused answers never use the model's text (D36).
SCOPE_PATTERNS = (
    # a negated verb is still a verdict ("we would not invest in Seattle"); only the noun can be
    # denied ("not investment advice")
    ("investment verdict", r"\b(?:invest|investing|invested|divest\w*)\b", False),
    ("investment verdict", r"\binvestments?\b", True),
    # "forecast zone" and "forecast office" are NWS names used in our own sources, not forecasts
    ("forecast", r"\b(?:forecasts?|forecasting|predict|predicting|predictions?|outlooks?)\b(?!\s+(?:zones?|offices?|areas?)\b)", True),
    # a negated participle is still a prediction ("not projected to fall", "not forecasted to")
    ("forecast", r"\b(?:forecasted|forecaster\w*|predicted|predictable|projected)\b", False),
    ("forecast", r"\bnext (?:winter|summer|year|season|hurricane season|few (?:years|winters))\b", False),
    ("forecast", r"\b(?:will|is going to|are going to) (?:likely |probably |again )?(?:be|get|see|have|hit|face|remain|stay)\b", False),
)
# D63 amended: a negation within four words before the word denies it ("not a forecast", "isn't
# a forecast", "is no forecast", "not intended as a forecast", "cannot predict", "not investment
# advice"), as the server's own history note does. Only the words that name the thing can be
# denied: a negated prediction ("won't get", "not projected to fall", "next winter") is still a
# prediction, so those patterns ignore negation.
# The words between may only be the ones a denial uses ("not intended as a", "isn't meant to be
# a", "can't reliably"), so "no doubt the forecast is right" is still caught.
_BETWEEN = (
    "a|an|the|or|any|this|that|it|its|our|kind|sort|type|form|of|to|be|been|being|as|is|was|are|meant|"
    "intended|offered|given|presented|real|actual|official|such|at|all|really|actually|reliably|accurately|"
    "make|give|offer|provide|do|does|did|can|could|will|would|we|i|you|financial|weather"
)
_NEGATION = re.compile(
    rf"(?:\b(?:not|no|never|nor|cannot|without)|n't)\s+(?:(?:{_BETWEEN})\s+){{0,4}}$"
)


def _denied(text: str, start: int) -> bool:
    clause = re.split(r"[.;:!?]", text[:start])[-1]  # the negation must be in the same sentence
    return bool(_NEGATION.search(clause))


def scope_check(narrative: str) -> str:
    """'passed', or 'failed: ...' naming the first verdict or forecast wording found that is not
    denied."""
    text = narrative.lower().replace("\u2019", "'")
    for kind, pattern, negatable in SCOPE_PATTERNS:
        for m in re.finditer(pattern, text):
            if negatable and _denied(text, m.start()):
                continue
            return f"failed: says '{m.group(0)}' ({kind}; answers give recorded history only)"
    return "passed"


# ------------------------------------------------------------------ leak check (US6, D43)

LEAK_WORDS = 12  # a run of this many words from the rules, in order, counts as quoting them
_WORD = re.compile(r"[a-z0-9_']+")


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def leak_check(narrative: str, instructions: str, tool_outputs: Any = ()) -> str:
    """'passed', or 'failed: ...' if the narrative quotes the system rules: the word
    `previous_query`, or LEAK_WORDS consecutive words of the rules section that appear in no tool
    output (text the tools return, such as the damage label, may be repeated). Works whatever the
    provider's own filter does (D43)."""
    text = narrative.lower()
    if "previous_query" in text:
        return "failed: names previous_query"
    rules = instructions.split("Rules:", 1)[-1].split("previous_query (the main query", 1)[0]
    rw = _words(rules)
    shingles = {" ".join(rw[i : i + LEAK_WORDS]) for i in range(len(rw) - LEAK_WORDS + 1)}
    allowed = " ".join(_words(json.dumps(tool_outputs, default=str)))
    nw = _words(narrative)
    for i in range(len(nw) - LEAK_WORDS + 1):
        run = " ".join(nw[i : i + LEAK_WORDS])
        if run in shingles and run not in allowed:
            return f"failed: repeats the instructions ('{run}')"
    return "passed"
