"""Environment variables (D48, D49): parsing, precedence, startup checks, and that no error or log
line ever contains a variable's value."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from northline import cli
from northline.config import load_config
from northline.env import NAMES, VARIABLES, EnvError, RuntimeEnv, apply_overrides, read_env
from tests.fixtures.build_fixture import CONFIG_DIR

SRC = Path(__file__).resolve().parents[2] / "src" / "northline"
SECRET = "SECRETVALUE-not-a-real-key"


def full_env(**extra: str) -> dict[str, str]:
    env = {
        "XAI_API_KEY": SECRET,
        "NORTHLINE_TOKENS": "a1:tok-one, a2:tok-two",
        "NORTHLINE_HOST": "0.0.0.0",
        "NORTHLINE_PORT": "9001",
        "NORTHLINE_CONFIG": "/etc/northline/config",
        "NORTHLINE_SNAPSHOTS": "/srv/snapshots",
        "NORTHLINE_SNAPSHOT": "20261208T185547Z",
        "NORTHLINE_AUDIT_DIR": "/srv/audit",
        "NORTHLINE_CACHE_DIR": "/srv/cache",
        "NORTHLINE_LLM_MODEL": "grok-4.3",
        "NORTHLINE_LLM_BASE_URL": "https://example.test/v1",
        "NORTHLINE_LLM_TIMEOUT_SECONDS": "12.5",
        "NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY": "7",
    }
    env.update(extra)
    return env


def test_every_variable_is_parsed():
    env = read_env(full_env())
    assert env.tokens == {"tok-one": "a1", "tok-two": "a2"}
    assert (env.host, env.port) == ("0.0.0.0", 9001)
    assert env.config == Path("/etc/northline/config") and env.snapshots == Path("/srv/snapshots")
    assert env.snapshot == "20261208T185547Z"
    assert env.audit_dir == Path("/srv/audit") and env.cache_dir == Path("/srv/cache")
    assert (env.llm_model, env.llm_base_url, env.llm_timeout_seconds) == ("grok-4.3", "https://example.test/v1", 12.5)
    assert env.max_questions_per_user_per_day == 7
    assert env.unknown == ()


def test_unset_and_empty_variables_are_none():
    assert read_env({}) == RuntimeEnv()
    assert read_env({name: "  " for name in NAMES}) == RuntimeEnv()


def test_tokens_and_secrets_stay_out_of_the_repr():
    text = repr(read_env(full_env()))
    assert "tok-one" not in text and SECRET not in text


@pytest.mark.parametrize("var", VARIABLES, ids=lambda v: v.name)
def test_a_placeholder_left_from_env_example_stops_startup(var):
    with pytest.raises(EnvError) as exc:
        read_env({var.name: var.placeholder})
    message = str(exc.value)
    assert var.name in message and "placeholder" in message and var.placeholder not in message


@pytest.mark.parametrize(
    "name, value",
    [
        ("NORTHLINE_PORT", "SECRETVALUE"),
        ("NORTHLINE_PORT", "0"),
        ("NORTHLINE_PORT", "70000"),
        ("NORTHLINE_LLM_TIMEOUT_SECONDS", "SECRETVALUE"),
        ("NORTHLINE_LLM_TIMEOUT_SECONDS", "-1"),
        ("NORTHLINE_LLM_TIMEOUT_SECONDS", "nan"),
        ("NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY", "0"),
        ("NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY", "SECRETVALUE"),
        ("NORTHLINE_LLM_BASE_URL", "ftp://SECRETVALUE"),
        ("NORTHLINE_SNAPSHOT", "../SECRETVALUE"),
        ("NORTHLINE_LLM_MODEL", "grok SECRETVALUE"),
        ("NORTHLINE_HOST", "0.0.0.0 SECRETVALUE"),
        ("NORTHLINE_TOKENS", "SECRETVALUE-without-a-colon"),
        ("NORTHLINE_TOKENS", "user:"),
        ("NORTHLINE_TOKENS", "user:t\u00f6k-SECRETVALUE"),
        ("NORTHLINE_TOKENS", "user:\u05d8\u05d5\u05e7\u05df-SECRETVALUE"),
        ("NORTHLINE_TOKENS", "user:has SECRETVALUE space"),
    ],
)
def test_an_invalid_value_names_the_variable_never_the_value(name, value):
    with pytest.raises(EnvError) as exc:
        read_env({name: value})
    assert name in str(exc.value)
    assert "SECRETVALUE" not in str(exc.value)
    if name == "NORTHLINE_TOKENS":
        assert value not in str(exc.value)


def test_unknown_northline_names_are_reported_as_likely_typos():
    env = read_env({"NORTHLINE_MODLE": "x", "NORTHLINE_PORT": "8000", "OTHER": "y"})
    assert env.unknown == ("NORTHLINE_MODLE",)


def test_overrides_change_llm_and_limits_but_never_the_config_version():
    cfg = load_config(CONFIG_DIR)
    out = apply_overrides(cfg, read_env(full_env()))
    assert out.version == cfg.version
    assert (out.settings.llm.model, out.settings.llm.base_url, out.settings.llm.timeout_seconds) == (
        "grok-4.3",
        "https://example.test/v1",
        12.5,
    )
    assert out.settings.limits.max_questions_per_user_per_day == 7
    # everything else is the TOML's
    assert out.settings.llm.reasoning_effort == cfg.settings.llm.reasoning_effort
    assert out.settings.llm.max_requests_per_question == cfg.settings.llm.max_requests_per_question
    assert out.settings.limits.max_question_chars == cfg.settings.limits.max_question_chars
    assert out.settings.measures == cfg.settings.measures and out.hubs == cfg.hubs
    assert apply_overrides(cfg, RuntimeEnv()) is cfg


def test_the_app_takes_tokens_pin_audit_folder_and_overrides_from_the_environment(snapshots_root, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from northline.api.app import create_app
    from tests.fixtures.build_fixture import SNAPSHOT_ID

    monkeypatch.setenv("NORTHLINE_TOKENS", "a1:tok-one")
    monkeypatch.setenv("NORTHLINE_SNAPSHOT", SNAPSHOT_ID)
    monkeypatch.setenv("NORTHLINE_AUDIT_DIR", str(tmp_path / "audit"))
    monkeypatch.setenv("NORTHLINE_LLM_MODEL", "grok-4.3")
    monkeypatch.setenv("NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY", "3")
    app = create_app(config_dir=CONFIG_DIR, snapshots_root=snapshots_root)
    assert app.state.snapshot_pinned and app.state.snapshot.snapshot_id == SNAPSHOT_ID
    assert app.state.audit.directory == tmp_path / "audit"
    assert app.state.config.settings.llm.model == "grok-4.3"
    assert app.state.config.settings.limits.max_questions_per_user_per_day == 3
    assert app.state.config.version == load_config(CONFIG_DIR).version
    with TestClient(app) as client:
        assert client.get("/v1/meta").status_code == 401
        assert client.get("/v1/meta", headers={"Authorization": "Bearer tok-one"}).status_code == 200


# ------------------------------------------------------------------ CLI precedence and checks


def _resolved(argv, environ):
    return cli.resolve(cli.build_parser().parse_args(argv), read_env(environ))


def test_precedence_is_flag_then_variable_then_default():
    env = {"NORTHLINE_CONFIG": "env-config", "NORTHLINE_SNAPSHOTS": "env-snaps", "NORTHLINE_HOST": "0.0.0.0", "NORTHLINE_PORT": "9001"}
    flags = _resolved(["--config", "flag-config", "--snapshots", "flag-snaps", "serve", "--host", "::1", "--port", "9002"], env)
    assert (flags.config, flags.snapshots, flags.host, flags.port) == (Path("flag-config"), Path("flag-snaps"), "::1", 9002)
    from_env = _resolved(["serve"], env)
    assert (from_env.config, from_env.snapshots, from_env.host, from_env.port) == (Path("env-config"), Path("env-snaps"), "0.0.0.0", 9001)
    defaults = _resolved(["serve"], {})
    assert (defaults.config, defaults.snapshots, defaults.host, defaults.port) == (
        cli.DEFAULT_CONFIG,
        cli.DEFAULT_SNAPSHOTS,
        cli.DEFAULT_HOST,
        cli.DEFAULT_PORT,
    )
    assert _resolved(["refresh"], {"NORTHLINE_CACHE_DIR": "env-cache"}).cache == Path("env-cache")
    assert _resolved(["refresh", "--cache", "flag-cache"], {"NORTHLINE_CACHE_DIR": "env-cache"}).cache == Path("flag-cache")
    assert _resolved(["refresh"], {}).cache == cli.DEFAULT_CACHE


@pytest.fixture
def no_uvicorn(monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    return calls


@pytest.fixture
def serve_env(monkeypatch, snapshots_root, tmp_path):
    monkeypatch.setenv("NORTHLINE_CONFIG", str(CONFIG_DIR))
    monkeypatch.setenv("NORTHLINE_SNAPSHOTS", str(snapshots_root))
    monkeypatch.setenv("NORTHLINE_AUDIT_DIR", str(tmp_path / "audit"))


def test_serve_stops_without_tokens(serve_env, no_uvicorn, capsys):
    assert cli.main(["serve"]) == 2
    err = capsys.readouterr().err
    assert "NORTHLINE_TOKENS is not set" in err and not no_uvicorn


def test_serve_without_a_key_starts_with_the_assistant_disabled(serve_env, no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("NORTHLINE_TOKENS", "a1:tok-one")
    monkeypatch.setenv("NORTHLINE_PORT", "9001")
    assert cli.main(["serve"]) == 0
    err = capsys.readouterr().err
    assert "XAI_API_KEY is not set, so the assistant is disabled" in err
    assert "1 user(s) can sign in" in err and "tok-one" not in err
    (app, kw), = no_uvicorn
    assert kw == {"host": "127.0.0.1", "port": 9001}
    assert app.state.tokens == {"tok-one": "a1"}


def test_serve_with_a_key_has_no_warning_and_never_prints_it(serve_env, no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("NORTHLINE_TOKENS", "a1:tok-one")
    monkeypatch.setenv("XAI_API_KEY", SECRET)
    assert cli.main(["serve"]) == 0
    captured = capsys.readouterr()
    assert "disabled" not in captured.err and SECRET not in captured.err + captured.out


def test_an_invalid_variable_stops_every_command_naming_it(no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("NORTHLINE_PORT", "<port>")
    for argv in (["serve"], ["rank", "winter"]):
        assert cli.main(argv) == 2
        err = capsys.readouterr().err
        assert "configuration error: NORTHLINE_PORT" in err and "<port>" not in err
    assert not no_uvicorn


def test_a_placeholder_key_stops_serve(serve_env, no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("NORTHLINE_TOKENS", "a1:tok-one")
    monkeypatch.setenv("XAI_API_KEY", "<your-xai-api-key>")
    assert cli.main(["serve"]) == 2
    assert "XAI_API_KEY still holds the placeholder" in capsys.readouterr().err and not no_uvicorn


def test_unknown_variables_are_warned_about(serve_env, no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("NORTHLINE_TOKENS", "a1:tok-one")
    monkeypatch.setenv("NORTHLINE_MODLE", "grok-4.3")
    assert cli.main(["serve"]) == 0
    assert "unknown variable NORTHLINE_MODLE ignored" in capsys.readouterr().err


def test_the_live_eval_stops_without_a_key(monkeypatch, capsys):
    monkeypatch.setenv("NORTHLINE_CONFIG", str(SRC.parents[1] / "config"))
    assert cli.main(["eval", "--live", "--no-save"]) == 2
    assert "XAI_API_KEY is not set; the live eval needs it" in capsys.readouterr().err


def test_a_placeholder_key_reaches_the_provider_as_not_configured(config, monkeypatch):
    from northline.assistant.providers.base import ProviderError
    from northline.assistant.providers.xai_responses import XAIResponsesProvider

    monkeypatch.setenv(config.settings.llm.api_key_env, "<your-xai-api-key>")
    with pytest.raises(ProviderError) as exc:
        XAIResponsesProvider(config.settings.llm)._get_client()
    assert exc.value.kind == "not_configured"


def test_only_the_env_module_reads_the_environment():
    readers = [
        str(p.relative_to(SRC))
        for p in SRC.rglob("*.py")
        if re.search(r"os\.environ|os\.getenv|getenv\(", p.read_text()) and p.name != "env.py"
    ]
    assert readers == []
