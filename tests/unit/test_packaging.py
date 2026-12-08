"""Offline checks of the committed environment template (D48) and the Docker files (D50, D51).

None of these read `.env`: it is the operator's file and is never opened by tests.
"""

from __future__ import annotations

import re
from pathlib import Path

from northline.env import VARIABLES

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / ".env.example"
ASSIGNMENT = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def example_assignments() -> list[tuple[int, str, str]]:
    lines = EXAMPLE.read_text().splitlines()
    return [(i, m[1], m[2]) for i, line in enumerate(lines) if (m := ASSIGNMENT.match(line))]


def test_env_example_lists_exactly_the_codes_variables_in_order():
    assert [name for _, name, _ in example_assignments()] == [v.name for v in VARIABLES]


def test_env_example_has_placeholders_only_never_values():
    by_name = {v.name: v for v in VARIABLES}
    for _, name, value in example_assignments():
        assert value == by_name[name].placeholder
        assert re.fullmatch(r"<[a-z:,-]+>", value), f"{name}: placeholder may hold no value, number or default"


def test_every_variable_in_env_example_has_a_comment_above_it():
    lines = EXAMPLE.read_text().splitlines()
    for i, name, _ in example_assignments():
        assert lines[i - 1].startswith("# "), f"{name} has no comment"


def test_env_example_holds_only_comments_assignments_and_blank_lines():
    for line in EXAMPLE.read_text().splitlines():
        assert not line or line.startswith("# ") or ASSIGNMENT.match(line), line


def test_env_example_is_committed_and_env_stays_ignored():
    ignore = (ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in ignore and ".env.*" in ignore and "!.env.example" in ignore


def test_readme_lists_every_variable():
    readme = (ROOT / "README.md").read_text()
    for v in VARIABLES:
        assert f"| `{v.name}` |" in readme, f"README.md has no row for {v.name}"


# ------------------------------------------------------------------------- image (D50)

DOCKERFILE = ROOT / "Dockerfile"


def test_dockerignore_keeps_secrets_data_and_the_audit_log_out_of_the_build():
    ignored = set((ROOT / ".dockerignore").read_text().splitlines())
    assert {".env", ".env.*", ".git", "data", "var", "config", "evals"} <= ignored


def test_the_dockerfile_never_copies_or_sets_a_secret():
    text = DOCKERFILE.read_text()
    for line in text.splitlines():
        if line.startswith(("COPY", "ADD")):
            assert ".env" not in line and not re.search(r"\s\.\s", line + " "), f"copies too much: {line}"
        if line.startswith(("ENV", "ARG")):
            assert not re.search(r"KEY|TOKEN|SECRET|NORTHLINE_", line), f"sets a secret or setting: {line}"


def test_the_image_runs_as_a_non_root_user_with_a_healthcheck_on_healthz():
    text = DOCKERFILE.read_text()
    users = re.findall(r"^USER (\S+)$", text, flags=re.M)
    assert users and users[-1] not in {"root", "0"}
    assert "HEALTHCHECK" in text and "/healthz" in text
    assert 'CMD ["northline", "serve"]' in text
    assert "--no-dev" in text and "--frozen" in text
