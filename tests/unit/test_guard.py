"""Number guard, dash normalisation and question limits (T028, research.md R13, R14)."""

from datetime import UTC, datetime

import pytest

from northline.assistant.guard import (
    DailyLimiter, LimitReached, QuestionError, allowed_numbers, check_numbers, check_question, normalise_dashes,
)

ALLOWED = allowed_numbers({"score": 0.8333, "value": 10.75, "share": 0.9, "label": "2021-22 to 2025-26"}, "top 3")


@pytest.mark.parametrize(
    "text",
    [
        "Alpha scores 0.8333.", "Alpha scores 0.83.", "about 10.75 days", "about 10.8 days", "about 11 days",
        "90% of seasons", "90 percent of seasons", "winters 2021-22 to 2025-26", "the top 3 hubs",
    ],
)
def test_allowed_variants(text):
    assert check_numbers(text, ALLOWED).passed


@pytest.mark.parametrize("text,bad", [("about 14.2 days", "14.2"), ("score 0.84", "0.84"), ("12 days", "12"),
                                      ("0.9 percent", None)])
def test_planted_numbers_fail(text, bad):
    result = check_numbers(text, ALLOWED)
    if bad is None:  # 0.9 is allowed as a number; the guard checks numbers, not wording
        assert result.passed
    else:
        assert not result.passed and result.failed_numbers == [bad]


def test_identifiers_are_not_numbers():
    allowed = allowed_numbers({"config_version": "cc5cc63ea099", "station": "USW00094846 Chicago O'Hare"})
    assert not check_numbers("99 days", allowed).passed  # digits inside the hash are not figures
    assert check_numbers("station USW00094846, config cc5cc63ea099", allowed).passed  # IDs are not checked
    assert check_numbers("Alpha is 3rd", allowed_numbers({"rank": 3})).passed
    assert check_numbers("Alpha is 4th", allowed_numbers({"rank": 3})).failed_numbers == ["4"]


def test_dashes():
    assert normalise_dashes("Alpha — first; 2021–22") == "Alpha - first; 2021 - 22"


def test_question_limits(config):
    assert check_question(config, "  Which hubs?  ") == "Which hubs?"
    with pytest.raises(QuestionError):
        check_question(config, " ")
    with pytest.raises(QuestionError):
        check_question(config, "x" * (config.settings.limits.max_question_chars + 1))


def test_daily_limit_resets_each_utc_day():
    lim = DailyLimiter(1)
    day1, day2 = datetime(2026, 12, 8, 23, tzinfo=UTC), datetime(2026, 12, 9, 0, 1, tzinfo=UTC)
    lim.take("u", day1)
    with pytest.raises(LimitReached):
        lim.take("u", day1)
    lim.take("v", day1)
    lim.take("u", day2)
