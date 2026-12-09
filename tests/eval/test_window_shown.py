"""D63, checked end to end: for a time not complete in the data ("this winter", "this year",
"right now"), every parameter shown to the user is the history window actually used, never the
year asked for: the answer's main query, each result's own query and windows, the ranking's
summary strip and CSV link on the page, the changed-parameters line, and the CSV itself."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
APP_JS = Path(__file__).resolve().parents[2] / "src" / "northline" / "web" / "app.js"
NODE = shutil.which("node")
CALLS = [
    ("rank_hubs", {"group": "winter", "window": "snow_season", "year": 2026}),  # this winter
    ("rank_hubs", {"group": "all", "window": "calendar_year", "year": 2026}),  # this year
    ("explain_ranking", {"hub_id": "alpha", "group": "all", "window": "calendar_year", "year": 2026}),  # right now
    ("get_hub_figures", {"hub_id": "alpha", "measures": ["snow_days"], "window": "calendar_year", "year": 2026}),
    ("compare_hubs", {"hub_ids": ["alpha", "bravo"], "window": "snow_season", "year": 2026}),
]


def _ask(client, q, cid=None):
    body = {"question": q} | ({"conversation_id": cid} if cid else {})
    resp = client.post("/v1/ask", json=body, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _no_2026(obj) -> bool:
    return "2026-27" not in json.dumps(obj) and '"year": 2026' not in json.dumps(obj)


@pytest.mark.parametrize("call", CALLS)
def test_d63_the_query_and_the_result_show_the_history_window(make_ask_client, call):
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[call]), ScriptedTurn(text="Here it is.")])
    a = _ask(client, "Which hub is most at risk this winter?")
    assert (a["query"]["window"], a["query"]["year"]) == ("history", None)
    data = a["results"][0]["data"]
    assert data["query"]["window"] == "history" and data["query"]["year"] is None
    assert _no_2026(a["query"]) and _no_2026(data)  # only the note names the period asked for
    assert len(a["notices"]) == 1 and "not complete in the stored data" in a["notices"][0]


def test_d63_a_follow_up_after_a_history_ranking_changes_no_window(make_ask_client):
    client, _, _ = make_ask_client([
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Here it is."),
        ScriptedTurn(tool_calls=[CALLS[0]]), ScriptedTurn(text="Here it is."),
    ])
    first = _ask(client, "Which hubs are worst in winter?")
    second = _ask(client, "And this winter?", first["conversation_id"])
    assert second["changed"] == [] and second["rank_changes"] == []


@pytest.mark.skipif(NODE is None, reason="needs Node for the page's render functions")
def test_d63_the_page_shows_the_history_window_and_links_the_history_csv(make_ask_client, api_client):
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[CALLS[0]]), ScriptedTurn(text="Here it is.")])
    a = _ask(client, "Which hub is most at risk this winter?")
    data = a["results"][0]["data"]
    script = (
        f"const ui = require({json.dumps(str(APP_JS))}); const d = {json.dumps(data)};"
        "process.stdout.write(JSON.stringify({csv: ui.csvUrl(d.query), strip: ui.summaryStrip(d), card: ui.renderRanking(d)}));"
    )
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert out["csv"] == "/v1/rankings/winter.csv"
    assert "2021-22 to 2025-26" in out["strip"] and "2026" not in out["strip"].replace("2026-11-30", "")
    assert "2026-27" not in out["card"]
    text = api_client.get(out["csv"], headers=T1).text
    assert "2021-22 to 2025-26" in text and "2026-27" not in text
