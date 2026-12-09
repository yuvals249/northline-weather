"""The README against the code: every API route is in the endpoint table (GET /healthz was
missing), the timeout row is the variable's help text from env.py (D57), and the Node
requirement of the page tests is stated."""

import re
from pathlib import Path

from northline.env import VARIABLES

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
PAGE_FILES = {"/", "/app.js", "/favicon.svg"}  # the demo page's own files, not API endpoints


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
