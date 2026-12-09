"""The README against the code: every API route is in the endpoint table (GET /healthz was
missing), the timeout row is the variable's help text from env.py (D57), and the Node
requirement of the page tests is stated."""

import re
import subprocess
from pathlib import Path

from northline.env import VARIABLES

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
PAGE_FILES = {"/", "/app.js", "/favicon.svg"}  # the analyst page's own files, not API endpoints


def test_every_api_route_is_in_the_endpoint_table():
    app_py = (ROOT / "src" / "northline" / "api" / "app.py").read_text()
    routes = {f"{m.upper()} {p}" for m, p in re.findall(r'@app\.(get|post)\("([^"]+)"', app_py) if p not in PAGE_FILES}
    table = set(re.findall(r"^\| `((?:GET|POST) [^`]+)` \|", README, re.M))
    assert routes == table, (routes - table, table - routes)


def test_the_timeout_row_is_the_help_text_and_names_the_d57_limits():
    help_text = next(v.help for v in VARIABLES if v.name == "NORTHLINE_LLM_TIMEOUT_SECONDS")
    assert f"| `NORTHLINE_LLM_TIMEOUT_SECONDS` | {help_text} |" in README
    assert "at most 30 s per request" in help_text and "at most 60 s per question" in help_text
    assert "configuration error" in help_text


def test_the_readme_says_the_page_tests_need_node_and_no_longer_says_thin():
    assert "Node must be" in README and "skipped" in README
    assert "thin demo" not in README
    assert "about 13 seconds" not in README


OLD_PAGE_NAMES = re.compile(r"\b(?:thin )?demo[ \n](?:UI|page|interface)\b|\b[aA] analyst\b", re.IGNORECASE)


def test_the_page_has_one_name_everywhere():
    """The web page is the "analyst page" in every doc, comment and docstring; the older names
    ("demo page", "demo UI", "thin demo ...") and "a analyst" must not come back."""
    root = Path(__file__).resolve().parents[2]
    tracked = subprocess.run(
        ["git", "ls-files", "*.md", "*.py", "*.js", "*.html", "*.toml"],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout.split()
    skip = ("evals/results/", "docs/ai-sessions/", ".claude/", ".specify/", "tests/unit/test_readme.py")
    found = []
    for name in tracked:
        if name.startswith(skip):
            continue
        for match in OLD_PAGE_NAMES.finditer((root / name).read_text(encoding="utf-8")):
            found.append(f"{name}: {match.group(0)!r}")
    assert not found, found
