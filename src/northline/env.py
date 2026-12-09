"""Environment variables: the one module that reads `os.environ` (D48, D49).

Whatever changes from one environment to the next is set here: secrets, sign-in tokens, where
the server listens, where the config, snapshots, audit log and download cache are, the model
endpoint and the daily question limit. The method itself (hubs, measures, thresholds, weights,
windows, prompt settings) stays in `config/*.toml`, whose hash is `config.version`; an override
here never changes that version.

Precedence: command-line flag, then variable, then the TOML or code default. An empty variable
counts as unset. An invalid value, or a placeholder left over from `.env.example`, raises
`EnvError` naming the variable, never its value.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from northline.config import LLM, MAX_QUESTION_SECONDS, MAX_REQUEST_SECONDS, Config, Limits


@dataclass(frozen=True)
class Variable:
    name: str
    help: str  # one line for `.env.example` and the README; no values or defaults
    placeholder: str
    secret: bool = False


VARIABLES: tuple[Variable, ...] = (
    Variable("XAI_API_KEY", "xAI API key for the assistant (/v1/ask); without it the assistant is disabled and everything else works", "<your-xai-api-key>", secret=True),
    Variable("NORTHLINE_TOKENS", "sign-in tokens as user:token pairs separated by commas, each token visible ASCII with no spaces; serve stops without it", "<user:token,user:token>", secret=True),
    Variable("NORTHLINE_HOST", "address the server listens on (Docker sets its own inside the container)", "<host>"),
    Variable("NORTHLINE_PORT", "port the server listens on; with Docker, the port published on 127.0.0.1", "<port>"),
    Variable("NORTHLINE_CONFIG", "configuration folder holding settings.toml and hubs.toml", "<config-dir>"),
    Variable("NORTHLINE_SNAPSHOTS", "folder holding the data snapshots", "<snapshots-dir>"),
    Variable("NORTHLINE_SNAPSHOT", "snapshot ID to pin; leave empty to use the newest snapshot", "<snapshot-id>"),
    Variable("NORTHLINE_AUDIT_DIR", "folder for the audit log, one JSON line per question", "<audit-dir>"),
    Variable("NORTHLINE_CACHE_DIR", "download cache for refresh", "<cache-dir>"),
    Variable("NORTHLINE_LLM_MODEL", "xAI model; overrides [llm].model in settings.toml", "<model>"),
    Variable("NORTHLINE_LLM_BASE_URL", "provider API address; overrides [llm].base_url", "<base-url>"),
    Variable(
        "NORTHLINE_LLM_TIMEOUT_SECONDS",
        f"seconds one model request may take: at most {MAX_REQUEST_SECONDS} s per request, and never more than "
        f"[llm].question_budget_seconds, the limit for all of a question's requests (at most {MAX_QUESTION_SECONDS} s per "
        "question, set only in config) (D57); a higher value stops the command with a configuration error; "
        "overrides [llm].timeout_seconds",
        "<seconds>",
    ),
    Variable("NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY", "questions each user may ask per day; overrides [limits].max_questions_per_user_per_day", "<questions-per-day>"),
)
NAMES = frozenset(v.name for v in VARIABLES)

_PLACEHOLDER = re.compile(r"^<[^<>]*>$")
_SNAPSHOT_ID = re.compile(r"^\d{8}T\d{6}Z$")
_VISIBLE_ASCII = re.compile(r"^[\x21-\x7e]+$")  # the same rule as the analyst page's sign-in bar (D52)


class EnvError(ValueError):
    """A variable is invalid. The message names the variable and never contains its value."""


@dataclass(frozen=True)
class RuntimeEnv:
    tokens: dict[str, str] = field(default_factory=dict, repr=False)  # token -> user ID
    host: str | None = None
    port: int | None = None
    config: Path | None = None
    snapshots: Path | None = None
    snapshot: str | None = None
    audit_dir: Path | None = None
    cache_dir: Path | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_timeout_seconds: float | None = None
    max_questions_per_user_per_day: int | None = None
    unknown: tuple[str, ...] = ()  # NORTHLINE_* names this code does not know (likely typos)


def _get(environ: Mapping[str, str], name: str) -> str | None:
    value = environ.get(name, "").strip()
    if not value:
        return None
    if _PLACEHOLDER.match(value):
        raise EnvError(f"{name} still holds the placeholder from .env.example; set a real value or remove the line")
    return value


def _int(environ, name: str, low: int, high: int | None = None) -> int | None:
    raw = _get(environ, name)
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError:
        raise EnvError(f"{name} must be a whole number") from None
    if value < low or (high is not None and value > high):
        raise EnvError(f"{name} must be between {low} and {high}" if high else f"{name} must be at least {low}")
    return value


def _float(environ, name: str) -> float | None:
    raw = _get(environ, name)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise EnvError(f"{name} must be a number of seconds") from None
    if not math.isfinite(value) or value <= 0:
        raise EnvError(f"{name} must be more than 0")
    return value


def _word(environ, name: str) -> str | None:
    value = _get(environ, name)
    if value is not None and any(c.isspace() for c in value):
        raise EnvError(f"{name} must not contain spaces")
    return value


def _path(environ, name: str) -> Path | None:
    value = _get(environ, name)
    return None if value is None else Path(value)


def read_env(environ: Mapping[str, str] | None = None) -> RuntimeEnv:
    """Parse and check every variable in `VARIABLES`."""
    from northline.api.auth import parse_tokens

    environ = os.environ if environ is None else environ
    for v in VARIABLES:  # placeholders in any variable, secrets included, stop startup
        _get(environ, v.name)
    raw_tokens = _get(environ, "NORTHLINE_TOKENS")
    try:
        tokens = parse_tokens(raw_tokens)
    except ValueError:
        raise EnvError("NORTHLINE_TOKENS must look like 'user1:token1,user2:token2'") from None
    if any(not _VISIBLE_ASCII.fullmatch(t) for t in tokens):  # D52: every token can be typed into the page
        raise EnvError("NORTHLINE_TOKENS: tokens may contain only visible ASCII characters, with no spaces")
    snapshot = _word(environ, "NORTHLINE_SNAPSHOT")
    if snapshot is not None and not _SNAPSHOT_ID.match(snapshot):
        raise EnvError("NORTHLINE_SNAPSHOT must be a snapshot ID such as 20260101T000000Z")
    base_url = _word(environ, "NORTHLINE_LLM_BASE_URL")
    if base_url is not None and not base_url.startswith(("https://", "http://")):
        raise EnvError("NORTHLINE_LLM_BASE_URL must start with https:// or http://")
    return RuntimeEnv(
        tokens=tokens,
        host=_word(environ, "NORTHLINE_HOST"),
        port=_int(environ, "NORTHLINE_PORT", 1, 65535),
        config=_path(environ, "NORTHLINE_CONFIG"),
        snapshots=_path(environ, "NORTHLINE_SNAPSHOTS"),
        snapshot=snapshot,
        audit_dir=_path(environ, "NORTHLINE_AUDIT_DIR"),
        cache_dir=_path(environ, "NORTHLINE_CACHE_DIR"),
        llm_model=_word(environ, "NORTHLINE_LLM_MODEL"),
        llm_base_url=base_url,
        llm_timeout_seconds=_float(environ, "NORTHLINE_LLM_TIMEOUT_SECONDS"),
        max_questions_per_user_per_day=_int(environ, "NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY", 1),
        unknown=tuple(sorted(n for n in environ if n.startswith("NORTHLINE_") and n not in NAMES)),
    )


def api_key(name: str, environ: Mapping[str, str] | None = None) -> str | None:
    """The provider key from the variable named in `[llm].api_key_env`, or None if unset."""
    return _get(os.environ if environ is None else environ, name)


def apply_overrides(cfg: Config, env: RuntimeEnv) -> Config:
    """The config with the [llm] and [limits] overrides from `env`; `cfg.version` is unchanged,
    because it describes the TOML files (D48)."""
    llm = {
        k: v
        for k, v in (
            ("model", env.llm_model),
            ("base_url", env.llm_base_url),
            ("timeout_seconds", env.llm_timeout_seconds),
        )
        if v is not None
    }
    limits = {}
    if env.max_questions_per_user_per_day is not None:
        limits["max_questions_per_user_per_day"] = env.max_questions_per_user_per_day
    if not llm and not limits:
        return cfg
    s = cfg.settings
    # D57 amended: an override is checked like the TOML value (model_copy alone would skip the
    # checks, so a 60 s timeout would be accepted and silently unused)
    budget = s.llm.question_budget_seconds
    if env.llm_timeout_seconds is not None and env.llm_timeout_seconds > min(MAX_REQUEST_SECONDS, budget):
        raise EnvError(
            f"NORTHLINE_LLM_TIMEOUT_SECONDS must be at most {min(MAX_REQUEST_SECONDS, budget):g} s "
            f"(D57: {MAX_REQUEST_SECONDS} s per request, within [llm].question_budget_seconds of {budget:g} s)"
        )
    try:
        new_llm = LLM.model_validate({**s.llm.model_dump(), **llm})
        new_limits = Limits.model_validate({**s.limits.model_dump(), **limits})
    except ValidationError as exc:
        names = {"model": "NORTHLINE_LLM_MODEL", "base_url": "NORTHLINE_LLM_BASE_URL",
                 "timeout_seconds": "NORTHLINE_LLM_TIMEOUT_SECONDS",
                 "max_questions_per_user_per_day": "NORTHLINE_MAX_QUESTIONS_PER_USER_PER_DAY"}
        bad = sorted({names.get(str(e["loc"][0]), str(e["loc"][0])) for e in exc.errors() if e["loc"]})
        raise EnvError(f"invalid override: {', '.join(bad) or 'environment'}") from None
    settings = s.model_copy(update={"llm": new_llm, "limits": new_limits})
    return cfg.model_copy(update={"settings": settings})
