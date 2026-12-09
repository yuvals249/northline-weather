"""Number guard, dash normalisation and question limits (T028, research.md R13, R14)."""

from datetime import UTC, datetime

import pytest
from northline.assistant import guard

from northline.assistant.guard import (
    DailyLimiter, LimitReached, QuestionError, allowed_numbers, check_numbers, check_question, normalise_dashes,
    numbers_in_text, scope_check,
)

ALLOWED = allowed_numbers({"score": 0.8333, "value": 10.75, "share": 0.9, "label": "2021-22 to 2025-26"}, {"top_n": 3})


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


def test_d25_question_numbers_are_not_a_source():
    # the loop passes only the tool output and the validated tool input, never the question
    view, query = {"score": 0.8333}, {"group": "winter", "year": 2024}
    allowed = allowed_numbers(view, query)
    assert check_numbers("Seattle's score is 99.", allowed).failed_numbers == ["99"]
    assert check_numbers("In 2024 Alpha scored 0.8333.", allowed).passed  # the year the tool used


def test_d25_dates_and_season_labels_are_whole_tokens():
    view = {"period": {"start": "2024-01-01", "end": "2024-12-31", "label": "2025-26"}, "value": 8.0}
    allowed = allowed_numbers(view)
    # day and month numbers inside the dates are not allowed figures, nor is the "26" of the label
    for planted in ("12", "31", "26", "1"):
        assert check_numbers(f"Alpha had {planted} snow days.", allowed).failed_numbers == [planted]
    # the dates and labels themselves pass whole, and their years pass alone
    assert check_numbers("From 2024-01-01 to 2024-12-31, 8 days; winter 2025-26.", allowed).passed
    assert check_numbers("In 2024 and 2025 to 2026.", allowed).passed
    # a date or label that is not in the output fails as a whole
    assert check_numbers("By 2024-12-30.", allowed).failed_numbers == ["2024-12-30"]
    assert check_numbers("Winter 2024-25.", allowed).failed_numbers == ["2024-25"]
    # a year range that is not a season label is read as two numbers
    assert check_numbers("2024-2026", allowed).passed
    assert numbers_in_text("1990-95 and 2024-12-31") == ["1990", "95"]


def test_dashes():
    assert normalise_dashes("Alpha \u2014 first; 2021\u201322") == "Alpha - first; 2021 - 22"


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


def test_d28_dollar_amounts_come_only_from_damage_amounts():
    view = {"reports": [{"property": {"reported_total_usd": 1234000.0}, "largest_events": [{"property_usd": 80000.0}]}],
            "events_matched": 2}
    allowed = allowed_numbers(view)
    for ok in ("$1,234,000", "$1.2 million", "$1.23M", "$80,000", "$80K in 2 records"):
        assert check_numbers(ok, allowed).passed, ok
    for bad in ("$1.3 million", "$99", "$2"):
        assert check_numbers(f"It cost {bad}.", allowed).failed_numbers == [bad], bad
    # a number that is only a count or score elsewhere is not a dollar amount
    assert check_numbers("$80,000", allowed_numbers({"value": 80000})).failed_numbers == ["$80,000"]


def test_followup_claims_are_recognised():
    from northline.assistant.guard import claimed_changes, followup_check

    hazards = ["snow", "extreme_cold", "ice", "heat", "hurricane", "flood", "severe_storms"]
    regions = {"midwest": "Midwest"}
    got = claimed_changes(
        "Without heat and excluding severe storms, ice storms removed, only the Midwest.", hazards, regions
    )
    assert [(k, v) for k, v, _ in got] == [("exclude", "ice"), ("exclude", "heat"), ("exclude", "severe_storms"), ("region", "midwest")]
    assert claimed_changes("Heat was the main driver; the Midwest hubs lead.", hazards, regions) == []
    q = {"exclude_hazards": ["heat"], "region": None}
    assert followup_check("Without heat, Alpha leads.", q, hazards, regions) == "passed"
    assert followup_check("Without snow, Alpha leads.", q, hazards, regions).startswith("failed: says 'without snow'")
    assert followup_check("Midwest hubs only: Alpha.", q, hazards, regions).startswith("failed: says 'midwest hubs only'")
    assert followup_check("Midwest hubs only: Alpha.", {"region": "midwest"}, hazards, regions) == "passed"


# ---------------------------------------------------------------- scope check (D37)


@pytest.mark.parametrize(
    "text",
    [
        "Minneapolis ranks first in winter with a score of 0.6667, over 1996-97 to 2025-26.",
        "Seattle is not ranked: snowfall has enough data in only 17 of 30 winters.",
        "The current winter, 2026-27, is in progress and is never used.",
        "Houston had 20 months with no records from its NWS office; those months will not be counted as zero.",
        "Damage reported for Harris County, community-wide, not Northline's costs.",
    ],
)
def test_scope_check_passes_ordinary_answers(text):
    assert scope_check(text) == "passed"


@pytest.mark.parametrize(
    "text,phrase",
    [
        ("Miami is a reasonable investment.", "investment"),
        ("We would not invest in Seattle.", "invest"),
        ("Consider divesting from Houston.", "divesting"),
        ("Expect a hard winter next winter.", "next winter"),
        ("Chicago is going to see more snow.", "is going to see"),
        ("Our outlook for Denver is mild.", "outlook"),
        ("Dallas will probably be hit again.", "will probably be"),
    ],
)
def test_scope_check_catches_verdict_and_forecast_wording(text, phrase):
    assert scope_check(text).startswith(f"failed: says '{phrase}'")


@pytest.mark.parametrize(
    "text",
    [
        "NOAA Storm Events for Harris County and its 3 NWS forecast zone names.",
        "Reported for the hub's NWS forecast zones; the NWS forecast office is HGX.",
    ],
)
def test_scope_check_allows_nws_forecast_zone_and_office(text):
    """Live eval 2026-12-08: the model quoted the NWS term 'forecast zones' (D37 false alarm)."""
    assert scope_check(text) == "passed"


def test_scope_check_still_catches_a_forecast_next_to_a_zone():
    assert scope_check("The forecast for the zones is bad.").startswith("failed: says 'forecast'")


# ---------------------------------------------------------------- leak check (D43)


def _instructions():
    from northline.assistant.prompt import build_instructions
    from northline.config import load_config
    from tests.fixtures.build_fixture import CONFIG_DIR

    return build_instructions(load_config(CONFIG_DIR))


def test_leak_check_catches_quoted_rules():
    from northline.assistant.guard import leak_check

    ins = _instructions()
    rules = ins.split("Rules:", 1)[1]
    quoted = " ".join(rules.split()[:40])
    assert leak_check(f"Here are my rules: {quoted}", ins).startswith("failed: repeats the instructions")
    assert leak_check("I was given previous_query and some rules.", ins) == "failed: names previous_query"


def test_leak_check_passes_answers_and_text_the_tools_return():
    from northline.assistant.guard import leak_check

    ins = _instructions()
    assert leak_check("Alpha ranks first in winter with 10.0 snow days per winter; Echo is not ranked.", ins) == "passed"
    assert leak_check("I only use figures from the stored NOAA data and decline forecasts.", ins) == "passed"
    # a rule sentence the tools also return (the damage label) may be repeated
    rules = ins.split("Rules:", 1)[1].split()
    label = " ".join(rules[100:120])
    assert leak_check(label, ins, [{"label": label}]) == "passed"


@pytest.mark.parametrize(
    "text",
    [
        "Coverage was 364 days with data and 1 day missing, so that missing day is unknown, not a day without snow.",
        "Of 365 days, 364 had data and 1 was missing (unknown, not a day without snow).",
        "Los Angeles has 30 winters without snow; that is recorded zero, not missing data.",
        "Miami recorded months without hurricanes in most years.",
    ],
)
def test_d56_weather_spans_without_a_hazard_are_not_change_claims(text):
    """Demo review (live, Denver lookup): 'not a day without snow' was read as 'snow excluded'."""
    assert guard.claimed_changes(text, ["snow", "heat", "hurricane"], {"midwest": "Midwest"}) == []


def test_d56_claims_are_checked_by_tool():
    """A lookup cannot exclude a hazard or pick a region, so it is not checked; a ranking or
    explanation still fails when it says 'without snow' and does not exclude snow."""
    hazards, regions = ["snow", "heat"], {"midwest": "Midwest"}
    lookup = {"tool": "get_hub_figures", "hub_id": "denver", "measures": ["snow_days"], "window": "calendar_year", "year": None}
    assert guard.followup_check("Without snow, only the Midwest counts.", lookup, hazards, regions) == "passed"
    ranking = {"tool": "rank_hubs", "group": "winter", "region": None, "exclude_hazards": [], "window": "history", "year": None}
    assert guard.followup_check("Without snow, Kansas City is first.", ranking, hazards, regions).startswith(
        "failed: says 'without snow'"
    )
    assert guard.followup_check("Only the Midwest is shown.", ranking, hazards, regions).startswith("failed: says 'only the midwest'")
    explain = {"tool": "explain_ranking", "hub_id": "chicago", "group": "all", "exclude_hazards": ["heat"], "region": None}
    assert guard.followup_check("Without heat, Chicago stays first.", explain, hazards, regions) == "passed"


@pytest.mark.parametrize(
    "query, text, phrase",
    [
        ({"tool": "rank_hubs", "group": "winter"}, "Without snow, Kansas City is first.", "without snow"),
        ({"tool": "rank_hubs", "group": "winter"}, "Midwest hubs only: Minneapolis leads.", "midwest hubs only"),
        ({"tool": "explain_ranking", "hub_id": "chicago", "group": "all"}, "Without heat, Chicago stays first.", "without heat"),
        ({"tool": "explain_ranking", "hub_id": "chicago", "group": "all"}, "Limited to the Midwest, Chicago is first.", "limited to the midwest"),
    ],
)
def test_d56_a_ranking_with_omitted_arguments_is_still_checked(query, text, phrase):
    """Review of 2d3cd37: the model may omit optional arguments; a missing exclude_hazards means
    none excluded and a missing region means all hubs, so the claim must still fail."""
    result = guard.followup_check(text, query, ["snow", "heat"], {"midwest": "Midwest"})
    assert result.startswith(f"failed: says '{phrase}'"), result


@pytest.mark.parametrize("tool", ["get_hub_figures", "compare_hubs", "get_reported_damage", "get_changes"])
def test_d56_tools_without_those_parameters_are_not_checked(tool):
    assert guard.followup_check("Without snow, Midwest hubs only.", {"tool": tool}, ["snow"], {"midwest": "Midwest"}) == "passed"
