"""D63 amended: the scope check (D37) treats a denied forecast or verdict word as a denial in
any common wording, not only the exact phrase "not a forecast", and still catches real forecast
and verdict wording, including a negated prediction."""

import pytest

from northline.assistant.guard import scope_check

DENIALS = [
    "This is history, not a forecast.",
    "This isn't a forecast.",
    "This isn’t a forecast.",
    "This is no forecast.",
    "It is not intended as a forecast.",
    "This is not meant to be a forecast.",
    "These figures are not a prediction of next season's weather totals.".replace("next season's ", ""),
    "We don't make forecasts.",
    "I can't predict the weather.",
    "We cannot reliably predict snow.",
    "Never a prediction, only history.",
    "Nor is it an outlook.",
    "This is not an investment verdict.",
    "This is not investment advice.",
    "It is not financial or investment advice.",
    "2026 is not complete, so this uses the history window, not a forecast.",
]
CAUGHT = [
    "The forecast for Alpha is bad.",
    "We predict more snow at Alpha.",
    "The outlook is grim.",
    "Invest in Alpha.",
    "Alpha is a good investment.",
    "Snow is projected to rise.",
    "Snow is not projected to fall.",  # a negated projection is still a projection
    "Snow is not predicted to fall.",
    "We would not invest in Seattle.",  # a negated verdict is still a verdict
    "Don't invest in Seattle.",
    "Alpha won't get less snow next winter.",
    "Alpha will get more snow.",
    "No doubt the forecast is right.",  # "no" does not deny "forecast" here
    "Not surprisingly, the forecast is bad.",
    "This is not a forecast. The forecast says snow.",  # the denial is in another sentence
]


@pytest.mark.parametrize("text", DENIALS)
def test_a_denial_in_any_common_wording_passes(text):
    assert scope_check(text) == "passed", text


@pytest.mark.parametrize("text", CAUGHT)
def test_real_forecast_or_verdict_wording_is_still_caught(text):
    assert scope_check(text).startswith("failed"), text
