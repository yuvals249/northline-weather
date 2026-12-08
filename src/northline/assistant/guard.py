"""Checks around the model (research.md R13, R14): question limits, the number guard, dashes.

Number guard: every number in the narrative must appear in what the tools returned to the model,
in the query parameters or in the question. A narrative number with d decimals matches an
allowed value rounded half up to d decimals (so 10.75 may be said as 10.8 or 11), and a share
may be said as a percentage (0.9 as 90%). Signs are ignored (a "-" is usually a range, as in
2025-26). Any other number fails, and the narrative is replaced by the template (decision D21).

A token that mixes letters and digits (a station ID such as USW00094846, the config hash, a
snapshot ID) is an identifier, not a figure: it neither counts as an allowed number nor is
checked. Ordinals ("3rd") are checked as numbers.
"""

from __future__ import annotations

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
_DASHES = re.compile(r"\s*[–—]\s*")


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


def numbers_in_text(text: str) -> list[str]:
    return _NUMBER.findall(text)


def _collect(value: Any, out: set[Decimal]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.add(abs(Decimal(str(value))))
    elif isinstance(value, str):
        for tok in numbers_in_text(value):
            d = _to_decimal(tok)
            if d is not None:
                out.add(d)
    elif isinstance(value, dict):
        for k, v in value.items():
            _collect(k, out)
            _collect(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _collect(v, out)


def allowed_numbers(*sources: Any) -> set[Decimal]:
    out: set[Decimal] = set()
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


def check_numbers(narrative: str, allowed: set[Decimal]) -> GuardResult:
    result = GuardResult()
    for m in _NARRATIVE_NUMBER.finditer(narrative):
        token = m.group(0).rstrip(",")
        percent = narrative[m.end() : m.end() + 1] == "%" or narrative[m.end() : m.end() + 8].lower().startswith(" percent")
        result.numbers_checked += 1
        if not number_allowed(token, allowed, percent):
            result.failed_numbers.append(token)
    result.passed = not result.failed_numbers
    return result
