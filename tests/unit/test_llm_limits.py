"""D57 amended (2026-12-09): one source of truth for the time limits. `[llm].timeout_seconds` (one
request) and `[llm].question_budget_seconds` (one question) are the values the loop uses; config
validation rejects anything above what D57 allows (30 s and 60 s) instead of capping it silently,
and an environment override is checked the same way. The documented default must be the value in
config/settings.toml, which must be the timeout the provider actually receives."""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from northline.assistant import loop
from northline.assistant.loop import Conversation, ask
from northline.assistant.providers.scripted import ScriptedProvider, ScriptedTurn
from northline.config import LLM, MAX_QUESTION_SECONDS, MAX_REQUEST_SECONDS, load_config
from northline.env import VARIABLES, EnvError, apply_overrides, read_env

ROOT = Path(__file__).resolve().parents[2]
REAL = load_config(ROOT / "config")
NAME = "NORTHLINE_LLM_TIMEOUT_SECONDS"


def llm(**changes):
    return LLM(**{**REAL.settings.llm.model_dump(), **changes})


def test_d57_amended_the_defaults_are_30_s_per_request_and_60_s_per_question():
    assert REAL.settings.llm.timeout_seconds == 30
    assert REAL.settings.llm.question_budget_seconds == 60


@pytest.mark.parametrize(
    "changes",
    [{"timeout_seconds": 31}, {"timeout_seconds": 60}, {"question_budget_seconds": 61},
     {"timeout_seconds": 30, "question_budget_seconds": 20}],
)
def test_d57_amended_config_rejects_limits_above_d57_instead_of_capping_them(changes):
    with pytest.raises(ValidationError):
        llm(**changes)


def test_d57_amended_lower_limits_are_allowed():
    assert llm(timeout_seconds=10, question_budget_seconds=25).question_budget_seconds == 25


def test_d57_amended_an_override_above_the_limit_is_an_error_naming_the_variable(snapshot):
    with pytest.raises(EnvError) as exc:
        apply_overrides(REAL, read_env({NAME: "60"}))
    assert NAME in str(exc.value) and "30" in str(exc.value)
    assert apply_overrides(REAL, read_env({NAME: "12.5"})).settings.llm.timeout_seconds == 12.5


def test_d57_amended_the_loop_has_no_limits_of_its_own():
    assert not hasattr(loop, "ATTEMPT_SECONDS") and not hasattr(loop, "QUESTION_BUDGET_SECONDS")


def test_d57_amended_the_provider_receives_the_configured_timeout(snapshot):
    """The effective value: what the first request of a question is given, from the real config."""
    provider = ScriptedProvider([ScriptedTurn(text="nothing looked up")] * 2)
    ask(REAL, provider, Conversation("c", "u", snapshot), "Which hubs are worst in winter?")
    assert provider.requests[0]["timeout"] == REAL.settings.llm.timeout_seconds
    lower = REAL.model_copy(update={"settings": REAL.settings.model_copy(update={"llm": llm(timeout_seconds=12)})})
    provider = ScriptedProvider([ScriptedTurn(text="nothing looked up")] * 2)
    ask(lower, provider, Conversation("c", "u", snapshot), "Which hubs are worst in winter?")
    assert provider.requests[0]["timeout"] == 12


def test_d57_amended_the_documented_default_is_the_effective_value():
    value = f"{REAL.settings.llm.timeout_seconds:g}"
    budget = f"{REAL.settings.llm.question_budget_seconds:g}"
    assert (MAX_REQUEST_SECONDS, MAX_QUESTION_SECONDS) == (30, 60)  # D57
    help_text = next(v.help for v in VARIABLES if v.name == NAME)  # limits, never the default (env.py)
    assert f"at most {MAX_REQUEST_SECONDS} s per request" in help_text
    assert f"at most {MAX_QUESTION_SECONDS} s per question" in help_text and "question_budget_seconds" in help_text
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    row = next(line for line in readme.splitlines() if line.startswith(f"| `{NAME}`"))
    assert row.rstrip().endswith(f"`[llm].timeout_seconds` (`{value}`) |"), row
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert f"# {help_text}" in example
    model = (ROOT / "specs/001-hub-weather-risk/data-model.md").read_text(encoding="utf-8")
    assert re.search(rf"^timeout_seconds = {value}\b", model, re.M)
    assert re.search(rf"^question_budget_seconds = {budget}\b", model, re.M)
    # no document still claims the old dead default
    for doc in ("README.md", ".env.example", "specs/001-hub-weather-risk/data-model.md"):
        assert not re.search(r"timeout_seconds[^\n]{0,20}\b(40|60)\b", (ROOT / doc).read_text(encoding="utf-8")), doc


def test_d57_amended_the_cli_stops_on_a_rejected_override_with_a_message_not_a_traceback(snapshots_root, capsys, monkeypatch):
    """An environment that still sets the old dead 60 s (as the old .env.example documented) now
    stops every command with a one-line configuration error naming the variable."""
    from northline.cli import main
    from tests.fixtures.build_fixture import CONFIG_DIR

    monkeypatch.setenv(NAME, "60")
    code = main(["--config", str(CONFIG_DIR), "--snapshots", str(snapshots_root), "rank", "winter"])
    err = capsys.readouterr().err
    assert code == 2 and err.startswith(f"configuration error: {NAME} must be at most 30 s") and "60" not in err.split("(")[0]
    assert "Traceback" not in err
