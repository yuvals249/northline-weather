"""Seasons and time windows, all bounds read from configuration (FR-005, FR-035).

- Winter season: the configured winter months (default November 1 to March 31), labelled by its
  two years, for example "2025-26".
- History: the configured number of most recent complete winters (default 30: 1996-97 to
  2025-26) and calendar years (1996-2025). The in-progress winter (2026-27) is never included.
- Snow season: July 1 to June 30, labelled like a winter.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Literal

from northline.config import Config, Measure

Window = Literal["history", "last_winter", "calendar_year", "snow_season"]
WINDOWS: tuple[str, ...] = ("history", "last_winter", "calendar_year", "snow_season")


class WindowError(ValueError):
    pass


@dataclass(frozen=True)
class Season:
    label: str
    start: date
    end: date
    kind: Literal["winter", "calendar_year", "snow_season"]

    @property
    def expected_days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def years(self) -> range:
        return range(self.start.year, self.end.year + 1)

    def contains(self, d: date) -> bool:
        return self.start <= d <= self.end


def _two_year_label(start_year: int) -> str:
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def winter_season(cfg: Config, start_year: int) -> Season:
    """The winter that starts in `start_year` (for example 2025 gives 2025-26)."""
    months = cfg.settings.windows.winter_months
    late = sorted(m for m in months if m >= 7)
    early = sorted(m for m in months if m < 7)
    if late:
        start = date(start_year, late[0], 1)
        end_year, end_month = (start_year + 1, early[-1]) if early else (start_year, late[-1])
    else:  # a winter entirely within one calendar year (not the default)
        start = date(start_year + 1, early[0], 1)
        end_year, end_month = start_year + 1, early[-1]
    end = date(end_year, end_month, calendar.monthrange(end_year, end_month)[1])
    return Season(_two_year_label(start_year), start, end, "winter")


def calendar_year(year: int) -> Season:
    return Season(str(year), date(year, 1, 1), date(year, 12, 31), "calendar_year")


def snow_season(start_year: int) -> Season:
    return Season(_two_year_label(start_year), date(start_year, 7, 1), date(start_year + 1, 6, 30), "snow_season")


def history_winters(cfg: Config) -> list[Season]:
    w = cfg.settings.windows
    last = w.last_winter_start_year
    return [winter_season(cfg, y) for y in range(last - w.history_seasons + 1, last + 1)]


def history_years(cfg: Config) -> list[Season]:
    w = cfg.settings.windows
    last = w.last_calendar_year
    return [calendar_year(y) for y in range(last - w.history_seasons + 1, last + 1)]


def last_winter(cfg: Config) -> Season:
    return winter_season(cfg, cfg.settings.windows.last_winter_start_year)


def in_progress_winter(cfg: Config) -> Season:
    """The winter after the last complete one; excluded from rankings and averages."""
    return winter_season(cfg, cfg.settings.windows.last_winter_start_year + 1)


def periods_for(cfg: Config, measure: Measure, window: str = "history", year: int | None = None) -> list[Season]:
    """The seasons a figure for `measure` is computed over, for a window."""
    if window == "history":
        return history_winters(cfg) if measure.period == "winter" else history_years(cfg)
    if window == "last_winter":
        return [last_winter(cfg)]
    hist = history_years(cfg)
    first, last = hist[0].start.year, hist[-1].start.year
    if window == "calendar_year":
        y = cfg.settings.windows.last_calendar_year if year is None else year
        if not first <= y <= last:
            raise WindowError(f"calendar year must be between {first} and {last}")
        return [calendar_year(y)]
    if window == "snow_season":
        y = cfg.settings.windows.last_winter_start_year if year is None else year
        winters = history_winters(cfg)
        if not winters[0].start.year <= y <= winters[-1].start.year:
            raise WindowError(
                f"snow season must start between {winters[0].start.year} and {winters[-1].start.year}"
            )
        return [snow_season(y)]
    raise WindowError(f"unknown window {window!r}; valid: {', '.join(WINDOWS)}")


def describe_window(periods: list[Season], window: str) -> dict:
    return {
        "window": window,
        "start": periods[0].start.isoformat(),
        "end": periods[-1].end.isoformat(),
        "label": periods[0].label if len(periods) == 1 else f"{periods[0].label} to {periods[-1].label}",
        "periods": len(periods),
    }


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")


def describe_periods(periods: list[Season]) -> str:
    """The window in words, with exact dates, so an answer never leaves "last year" ambiguous (FR-005)."""
    first, last = periods[0], periods[-1]
    if len(periods) == 1:
        name = {"calendar_year": "calendar year", "winter": "winter", "snow_season": "snow season"}[first.kind]
        return f"{name} {first.label} ({first.start.isoformat()} to {first.end.isoformat()})"
    if first.kind == "winter":
        months = f"{_MONTHS[first.start.month - 1]} to {_MONTHS[first.end.month - 1]}"
        return f"{len(periods)} winters, {first.label} to {last.label} ({months}), averaged per winter"
    return f"{len(periods)} calendar years, {first.label} to {last.label}, averaged per year"


def window_alternatives(cfg: Config, measure: Measure, window: str, year: int | None) -> list[dict]:
    """The other windows a figure can be asked for, each with its default year and description."""
    w = cfg.settings.windows
    options = [
        ("history", None),
        ("last_winter", None),
        ("calendar_year", w.last_calendar_year),
        ("snow_season", w.last_winter_start_year),
    ]
    out = []
    for win, y in options:
        if win == window and (y is None or year in (None, y)):
            continue
        out.append({"window": win, "year": y, "description": describe_periods(periods_for(cfg, measure, win, y))})
    return out
