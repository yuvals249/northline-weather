"""Analyst page (T031): the page is served, and its renderer shows what the results say.

`src/northline/web/app.js` holds pure functions from API results to HTML; this test runs them
in Node on a real `/v1/ask` answer and checks decisions D16, D18 and D19 in the output.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from northline.assistant.providers.scripted import ScriptedTurn

T1 = {"Authorization": "Bearer token-one"}
APP_JS = Path(__file__).resolve().parents[2] / "src" / "northline" / "web" / "app.js"
NODE = shutil.which("node")


def render(answer: dict) -> str:
    script = f"const ui = require({json.dumps(str(APP_JS))}); process.stdout.write(ui.renderAnswer({json.dumps(answer)}));"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return out.stdout


def test_page_is_served_and_uses_only_the_public_api(api_client):
    page = api_client.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    html = page.text
    assert '<script src="/app.js"></script>' in html
    assert "sessionStorage" in html and "conversation_id" in html
    js = api_client.get("/app.js")
    assert js.status_code == 200 and "renderAnswer" in js.text and "createSession" in js.text
    # D52: every request goes through the session in app.js: /v1/meta to check a token, /v1/ask,
    # and CSV URLs from csvUrl
    assert "fetch(" not in html
    assert set(re.findall(r'(?:send\(t, |authorized\()"(/[^"]*)"', js.text)) == {"/v1/ask", "/v1/meta"}
    assert "authorized(url" in js.text and "/v1/rankings/" in js.text
    assert "\u2013" not in html + js.text and "\u2014" not in html + js.text


def test_page_has_a_sign_in_bar_shown_on_load_and_no_prompt(api_client):
    """D52: the token is entered in a sign-in bar, never window.prompt; the bar is drawn on load."""
    html = api_client.get("/").text
    js = api_client.get("/app.js").text
    assert "prompt(" not in html + js
    for element in ('id="signin"', 'id="token" type="password"', 'id="signin-button"', 'id="retry"', 'id="change-token"', 'id="signin-message"'):
        assert element in html
    assert html.index('id="signin"') < html.index('id="ask"')  # above the question box
    assert "runCheck(session.check());\n})();" in html  # the stored token is checked on load
    assert "Northline.messagePlace(r.kind)" in html and "entry.remove()" in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_rendered_answer_shows_location_not_ranked_and_status_words(make_ask_client, d19_config_dir):
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, _ = make_ask_client(turns, config_dir=d19_config_dir)
    answer = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    data = answer["results"][0]["data"]
    html = render(answer)

    assert "Alpha ranks first." in html
    # ranking table rows come from results, in order
    assert re.findall(r'<tr data-hub="([a-z]+)"', html) == [r["hub_id"] for r in data["rows"]]
    # D16: station, station county and event county for every hub, with the note where they differ
    for entry in data["rows"] + data["not_ranked"]:
        loc = entry["location"]
        assert loc["station_id"] in html and loc["station_county"] in html and loc["event_county"] in html
    alpha_loc = data["rows"][0]["location"] if data["rows"][0]["hub_id"] == "alpha" else None
    alpha_loc = alpha_loc or next(r["location"] for r in data["rows"] if r["hub_id"] == "alpha")
    # the note's decision number is a small reference on the page (fix round, item 10)
    assert alpha_loc["note"].endswith(" (decision D16).")
    assert alpha_loc["note"].replace(" (decision D16).", ". ") + '<span class="ref" title="Decision D16 in docs/decisions.md">D16</span>' in html
    # D18: the not-ranked hub is listed below the table with its reason and its figures
    echo, hotel = data["not_ranked"]
    section = html.split('<div class="not-ranked">', 1)[1]
    assert f'data-hub="{echo["hub_id"]}"' in section and echo["reason"] in section
    assert '<span class="status">insufficient data</span>' in section
    assert 'data-hub="echo"' not in html.split('<div class="not-ranked">', 1)[0]  # not given a rank
    # D19: alpha's ice is shown as "not applicable", never as 0
    alpha_row = re.search(r'<tr data-hub="alpha"[^>]*>(.*?)</tr>', html).group(1)
    assert '<span class="status">not applicable</span>' in alpha_row
    ice = next(f for f in next(r for r in data["rows"] if r["hub_id"] == "alpha")["figures"] if f["measure_id"] == "ice_storms")
    assert ice["value"] is None and ice["status"] == "not_applicable"
    # parameters used, sources, data as of, CSV download for the same query
    assert "Parameters used" in html and "Sources" in html and f"Data as of {data['data_as_of']}" in html
    assert 'data-csv="/v1/rankings/winter.csv"' in html
    # D22: column headers are readable names, with the full config label on hover
    labels = {m["id"]: m["label"] for m in data["parameters_used"]["measures"]}
    headers = re.findall(r'<th role="columnheader" title="([^"]*)">([^<]*)</th>', html)
    assert headers == [(labels[m], m.replace("_", " ").capitalize()) for m in data["query"]["measures"]]
    assert "<th>cold_days</th>" not in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_rendered_template_answer_and_escaping(make_ask_client):
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "region": "midwest", "exclude_hazards": ["snow"]})]),
             ScriptedTurn(text="<script>alert(1)</script> 99 days")]
    client, _, _ = make_ask_client(turns)
    answer = client.post("/v1/ask", json={"question": "Midwest without snow?"}, headers=T1).json()
    html = render(answer)
    assert answer["narrative_source"] == "template"  # 99 is not in any result
    assert "<script>" not in html
    assert ("The model's text was not used (it named a number not found in the results). "
            "The text was written by fixed rules from the results.") in html
    assert 'data-csv="/v1/rankings/winter.csv?region=midwest&amp;exclude=snow"' in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_rendered_explanation_side_by_side(make_ask_client, d19_config_dir):
    turns = [
        ScriptedTurn(tool_calls=[("explain_ranking", {"hub_id": "alpha", "other_hub_id": "echo"})]),
        ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns, config_dir=d19_config_dir)
    answer = client.post("/v1/ask", json={"question": "Why is Alpha above Echo?"}, headers=T1).json()
    data = answer["results"][0]["data"]
    html = render(answer)
    assert '<section class="explanation">' in html and data["statement"] in html
    assert re.findall(r'<tr data-measure="([a-z_]+)"', html) == data["query"]["measures"]
    # D19: alpha's ice is "not applicable" in figure and scaled cells, contribution 0
    ice = re.search(r'<tr data-measure="ice_storms"[^>]*>(.*?)</tr>', html).group(1)
    assert ice.count('<span class="status">not applicable</span>') == 2 and 'data-label="Alpha contribution">0.0000</td>' in ice
    # D18: echo is not ranked: its reason, no scaled value or contribution
    echo = re.search(r'<li data-hub="echo">(.*?)</li>', html).group(1)
    assert "not ranked - insufficient snowfall data" in echo and "rank " not in echo.split("not ranked")[0]
    snow = re.search(r'<tr data-measure="snow_days"[^>]*>(.*?)</tr>', html).group(1)
    assert '<span class="status">insufficient data</span>' in snow
    assert [c for c in ("Echo scaled", "Echo contribution", "Difference") if f'data-label="{c}">-</td>' in snow] == ["Echo scaled", "Echo contribution", "Difference"]
    assert snow.count(">-</td>") == 3
    # D16 location for both hubs, sources and data as of
    for h in (data["hub_a"], data["hub_b"]):
        assert h["location"]["station_id"] in html and h["location"]["event_county"] in html
    assert f"Data as of {data['data_as_of']}" in html and "\u2013" not in html and "\u2014" not in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_rendered_lookup_shows_window_coverage_and_alternatives(make_ask_client):
    args = {"hub_id": "alpha", "measures": ["snow_days", "ice_storms"], "window": "calendar_year", "year": 2024}
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("get_hub_figures", args)]), ScriptedTurn(text=None)])
    answer = client.post("/v1/ask", json={"question": "Snow days and ice storms at Alpha in 2024?"}, headers=T1).json()
    data = answer["results"][0]["data"]
    html = render(answer)
    assert '<section class="figures">' in html
    assert re.findall(r'<tr data-measure="([a-z_]+)"', html) == ["snow_days", "ice_storms"]
    snow = re.search(r'<tr data-measure="snow_days"[^>]*>(.*?)</tr>', html).group(1)
    assert "calendar year 2024 (2024-01-01 to 2024-12-31)" in snow and "346 of 366 days with data, 20 missing" in snow
    assert data["location"]["station_id"] in html and data["location"]["event_county"] in html
    for option in data["alternatives"]:
        assert option["description"] in html
    # every event count shows the records it was made from (FR-037)
    assert "<summary>1 Storm Events record</summary>1003</details>" in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_rendered_comparison_shows_figures_storms_records_and_not_applicable(make_ask_client):
    args = {"hub_ids": ["golf", "hotel", "alpha"], "hazards": ["hurricane", "flood"]}
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("compare_hubs", args)]), ScriptedTurn(text=None)])
    answer = client.post("/v1/ask", json={"question": "Golf, Hotel and Alpha on hurricanes and floods?"}, headers=T1).json()
    html = render(answer)
    assert '<section class="comparison">' in html and "Not a ranking" in html
    assert re.findall(r'<tr data-measure="([a-z_]+)"', html) == ["hurricanes", "floods"]
    hurr = re.search(r'<tr data-measure="hurricanes"[^>]*>(.*?)</tr>', html).group(1)
    golf = re.search(r'<td data-hub="golf"[^>]*>(.*?)</td>', hurr).group(1)
    assert "0.60" in golf and "HURDAT2 covers 5 of 5 years" in golf
    # the wording follows the engine's years_from (D59 amended), not the dataset's name
    assert '"years_from": "hurdat2"' in json.dumps(answer) and '"years_from": "storm_events"' in json.dumps(answer)
    renamed = json.loads(json.dumps(answer).replace("NHC HURDAT2 Atlantic best track", "NHC best track"))
    assert "HURDAT2 covers 5 of 5 years" in render(renamed)
    assert "Hits: ALPHA (2022-09-28, AL012022), BRAVO (2024-10-09, AL022024), CHARLIE (2024-10-11, AL032024)" in golf
    alpha = re.search(r'<td data-hub="alpha"[^>]*>(.*?)</td>', hurr).group(1)
    assert '<span class="status">not applicable</span>' in alpha and "0.00" not in alpha
    flood = re.search(r'<tr data-measure="floods"[^>]*>(.*?)</tr>', html).group(1)
    assert "<summary>3 Storm Events records</summary>2901, 2902, 2903</details>" in flood
    assert flood.endswith(">Golf</td>")  # highest
    for hub in answer["results"][0]["data"]["hubs"]:
        assert hub["location"]["station_id"] in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_rendered_damage_is_a_separate_labelled_panel(make_ask_client, config):
    args = {"hub_ids": ["alpha", "echo"], "measures": ["ice_storms", "snow_days"]}
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("get_reported_damage", args)]), ScriptedTurn(text=None)])
    answer = client.post("/v1/ask", json={"question": "What has winter weather cost Alpha and Echo?"}, headers=T1).json()
    html = render(answer)
    panel = html.split('<section class="damage">', 1)[1]
    assert panel.startswith("<h3>Reported damage</h3>") and config.settings.damage.label in panel
    ice = re.search(r'data-hub="alpha" data-measure="ice_storms">(.*?)</div>', panel, re.S).group(1)
    assert '<tr data-event="1002">' in ice and '<span class="status">not reported</span>' in ice  # blank, never $0
    assert "<td>$25,000</td>" in ice and "<td>$0</td>" in ice  # 1003 reported 0.00K
    echo = re.search(r'data-hub="echo" data-measure="snow_days">(.*?)</div>', panel, re.S).group(1)
    assert "insufficient data" in echo and "$" not in echo
    assert "Records not included: 1 (station days unknown 1)" in echo


def _row(html: str, hub_id: str) -> str:
    return html.split(f'<tr data-hub="{hub_id}"', 1)[1].split("</tr>", 1)[0]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d53_ranking_table_names_the_office_and_the_months(make_ask_client):
    """Demo review: the page showed office gaps only in the CSV. Each ranked or not-ranked hub with
    a gap now says, in its notes, which measure, which NWS office and N of M months."""
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, _ = make_ask_client(turns)
    html = render(client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json())
    note = "Ice storms: NWS office FXA has no records in 1 of 20 months; a 0 there is not confirmed"
    for hub in ("alpha", "bravo"):
        assert note in _row(html, hub)
    assert "office-gaps" not in _row(html, "charlie")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d54_model_sentence_is_shown_once(make_ask_client):
    """Demo review: "Heat is not part of the winter ranking, so excluding it changes nothing." was
    shown twice, the model's text and a notice line right below it."""
    sentence = "Heat is not part of the winter ranking, so excluding it changes nothing."
    turns = [
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first."),
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "exclude_hazards": ["heat"]})]),
        ScriptedTurn(text=sentence + " The order is the same."),
    ]
    client, _, _ = make_ask_client(turns)
    first = client.post("/v1/ask", json={"question": "Which hubs get hit worst in winter?"}, headers=T1).json()
    second = client.post("/v1/ask", json={"question": "but without heat?", "conversation_id": first["conversation_id"]}, headers=T1).json()
    html = render(second)
    assert second["narrative_source"] == "model" and html.count(sentence) == 1
    assert '<p class="note notice">' not in html
    assert "<li>Excluded hazards: heat (not part of this ranking)</li>" in html  # the parameters list
    assert "changes nothing:" not in html  # the old parameters line repeated the narrative


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("text", ["Alpha ranks first.", None], ids=["model-text", "template"])
def test_d54_newer_snapshot_sentence_is_shown_once(text, snapshots_root, tmp_path, monkeypatch):
    """The server adds the newer-snapshot sentence to the narrative (FR-036) and also lists it in
    notices; the page printed it twice. On both paths it is now shown once."""
    from fastapi.testclient import TestClient

    from northline.api.app import create_app
    from northline.assistant.providers.scripted import ScriptedProvider
    from tests.fixtures.build_fixture import CONFIG_DIR, SNAPSHOT_ID

    monkeypatch.setenv("NORTHLINE_TOKENS", "analyst1:token-one")
    root = tmp_path / "snapshots"
    shutil.copytree(snapshots_root / SNAPSHOT_ID, root / SNAPSHOT_ID)
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text=text)] * 2
    app = create_app(config_dir=CONFIG_DIR, snapshots_root=root, provider=ScriptedProvider(turns), audit_dir=tmp_path / "a")
    with TestClient(app) as client:
        first = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
        newer = "20261201T000000Z"
        shutil.copytree(root / SNAPSHOT_ID, root / newer)
        manifest = json.loads((root / newer / "manifest.json").read_text())
        manifest["snapshot_id"] = newer
        (root / newer / "manifest.json").write_text(json.dumps(manifest))
        follow = client.post("/v1/ask", json={"question": "same again", "conversation_id": first["conversation_id"]}, headers=T1).json()
    assert follow["narrative_source"] == ("model" if text else "template")
    (sentence,) = follow["notices"]
    assert follow["narrative"].count(sentence) == 1  # API clients still get it in the narrative
    assert render(follow).count(f"a newer snapshot {newer} exists") == 1


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_rendered_follow_up_shows_what_changed_and_who_moved(make_ask_client):
    turns = [
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all"})]), ScriptedTurn(text=None),
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all", "exclude_hazards": ["heat"]})]), ScriptedTurn(text=None),
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter", "exclude_hazards": ["heat"]})]), ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns)
    first = client.post("/v1/ask", json={"question": "Rank all hazards"}, headers=T1).json()
    second = client.post("/v1/ask", json={"question": "without heat?", "conversation_id": first["conversation_id"]}, headers=T1).json()
    html = render(second)
    assert '<p class="meta changed">Changed from the previous answer: excluded hazards</p>' in html
    assert second["rank_changes"]
    for c in second["rank_changes"]:
        assert f'<tr data-hub="{c["hub_id"]}" class="moved" role="row">' in html
        before = "not ranked" if c["before"] is None else c["before"]
        assert f'<span class="was">(was {before})</span>' in html
    third = client.post("/v1/ask", json={"question": "winter, without heat", "conversation_id": first["conversation_id"]}, headers=T1).json()
    html = render(third)
    # D54: said once, in the narrative, not again as a notice line below it
    assert html.count("Heat is not part of the winter ranking, so excluding it changes nothing.") == 1
    assert '<p class="note notice">' not in html
    assert "<li>Excluded hazards: heat (not part of this ranking)</li>" in html


def render_ranking(data: dict) -> str:
    script = f"const ui = require({json.dumps(str(APP_JS))}); process.stdout.write(ui.renderRanking({json.dumps(data)}));"
    return subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize(
    "exclude, line",
    [
        (["heat"], "Excluded hazards: heat (not part of this ranking)"),
        (["heat", "hurricane"], "Excluded hazards: heat (not part of this ranking), hurricane (not part of this ranking)"),
        (["heat", "ice"], "Excluded hazards: heat (not part of this ranking), ice"),  # mixed: ice is in the winter ranking
        (["ice"], "Excluded hazards: ice"),
    ],
    ids=["one-not-in-view", "all-not-in-view", "mixed", "all-in-view"],
)
def test_d54_parameters_mark_only_hazards_not_in_the_ranking(api_client, exclude, line):
    data = api_client.get("/v1/rankings/winter", params={"exclude": exclude}, headers=T1).json()
    assert data["parameters_used"]["excluded_hazards"] == exclude
    html = render_ranking(data)
    assert f"<li>{line}</li>" in html and html.count("Excluded hazards:") == 1
    assert "changes nothing" not in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_refusal_evidence_and_scope_check_are_shown(make_ask_client):
    """D36 and D37 in the UI: attached evidence is labelled; a replaced verdict says why."""
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("decline", {"reason": "investment", "offer_evidence": ["golf"]})])])
    answer = client.post("/v1/ask", json={"question": "Should we invest in Golf?"}, headers=T1).json()
    html = render(answer)
    assert "decision stays with Northline" in html and "attached as evidence" in html
    assert "Recorded figures" in html and '<table' in html  # the explanation table is rendered

    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all"})]), ScriptedTurn(text="Golf is a sound investment.")]
    client, _, _ = make_ask_client(turns)
    answer = client.post("/v1/ask", json={"question": "Tell me about Golf"}, headers=T1).json()
    html = render(answer)
    assert "investment verdict or a forecast" in html and "sound investment" not in html


# ---------------------------------------------------------------- sign-in and requests (D52)

SESSION_JS = r"""
const ui = require(APP);
const store = new Map(SEED);
const storage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
const queue = RESPONSES;
const sent = [];
function fakeFetch(url, init) {
  sent.push({ url: url, method: init.method, authorization: init.headers.Authorization });
  const r = queue.shift();
  if (!r) return Promise.reject(new Error("unexpected request to " + url));
  if (r.reject) return Promise.reject(new TypeError("Failed to fetch"));
  return Promise.resolve(new Response(r.body, { status: r.status, headers: r.headers }));
}
const session = ui.createSession({ fetch: fakeFetch, storage: storage });
(async () => {
  const out = [];
  for (const step of STEPS) {
    let result;
    if (step.op === "state") result = session.state();
    if (step.op === "check") result = await session.check();
    if (step.op === "signIn") result = await session.signIn(step.token);
    if (step.op === "ask") {
      result = await session.ask(step.question, null);
      if (result.body) result = { kind: result.kind, conversation_id: result.body.conversation_id, html: ui.renderAnswer(result.body) };
    }
    if (step.op === "csv") {
      result = await session.csv(step.url);
      if (result.blob) result = { kind: result.kind, name: result.name, text: await result.blob.text() };
    }
    const state = session.state();
    out.push({
      op: step.op, result: result, stored: storage.getItem("northline-token"), sent: sent.length,
      state: state, bar: ui.barView(state, false).status,
      place: result && result.kind ? ui.messagePlace(result.kind) : null,
    });
  }
  process.stdout.write(JSON.stringify({ steps: out, sent: sent, messages: ui.MESSAGES, left: queue.length }));
})();
"""


def run_session(steps, responses, seed=None) -> dict:
    """Run app.js's createSession in Node with a fake fetch that replays `responses` in order."""
    script = (
        SESSION_JS.replace("APP", json.dumps(str(APP_JS)))
        .replace("SEED", json.dumps(list((seed or {}).items())))
        .replace("RESPONSES", json.dumps(responses))
        .replace("STEPS", json.dumps(steps))
    )
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


def node_eval(expression: str):
    script = f"const ui = require({json.dumps(str(APP_JS))}); process.stdout.write(JSON.stringify({expression}));"
    return json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)


def recorded(resp) -> dict:
    """A real server response, as the fake fetch replays it."""
    keep = ("content-type", "content-disposition")
    return {"status": resp.status_code, "headers": {k: v for k, v in resp.headers.items() if k in keep}, "body": resp.text}


QUESTION = "Which hubs are worst in winter?"
WRONG = {"Authorization": "Bearer wrong-token"}
REJECT = {"reject": True}
SIGNED_IN = "Signed in."


@pytest.fixture
def ask_client(make_ask_client):
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, _ = make_ask_client(turns)
    return client


@pytest.fixture
def meta(api_client):
    """The real GET /v1/meta answers: 401 for a wrong token, 200 for a right one."""
    wrong, right = api_client.get("/v1/meta", headers=WRONG), api_client.get("/v1/meta", headers=T1)
    assert wrong.status_code == 401 and right.status_code == 200
    return {"401": recorded(wrong), "200": recorded(right)}


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_bar_says_signed_in_only_for_an_accepted_token():
    views = node_eval(
        '["signed-in", "unchecked", "signed-out"].map((s) => [ui.barView(s, false), ui.barView(s, true)])'
    )
    (signed_in, checking1), (unchecked, checking2), (signed_out, checking3) = views
    assert signed_in == {"status": SIGNED_IN, "field": False, "signIn": False, "change": True, "retry": False}
    assert unchecked == {"status": "Not signed in.", "field": True, "signIn": True, "change": False, "retry": True}
    assert signed_out == {"status": "Not signed in.", "field": True, "signIn": True, "change": False, "retry": False}
    assert {v["status"] for v in (checking1, checking2, checking3)} == {"Checking..."}
    places = node_eval('["unauthorized", "signin", "error", "network", "ok"].map(ui.messagePlace)')
    assert places == ["bar", "bar", "log", "log", "log"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_sign_in_checks_the_token_with_the_server_first(meta):
    """The browser-check bug: a wrong token showed "Signed in." until the first question."""
    run = run_session(
        [
            {"op": "check"},  # page load, nothing stored
            {"op": "signIn", "token": "wrong-token"},
            {"op": "signIn", "token": "  token-one  "},
        ],
        [meta["401"], meta["200"]],
    )
    on_load, wrong, right = run["steps"]
    assert on_load["result"] == {"kind": "signin", "message": None} and on_load["sent"] == 0
    assert on_load["state"] == "signed-out" and on_load["bar"] == "Not signed in."
    assert wrong["result"] == {"kind": "unauthorized", "status": 401, "message": "Invalid sign-in token. Please enter it again."}
    assert wrong["stored"] is None and wrong["state"] == "signed-out" and wrong["bar"] != SIGNED_IN
    assert right["result"] == {"kind": "ok", "status": 200}
    assert right["stored"] == "token-one" and right["state"] == "signed-in" and right["bar"] == SIGNED_IN
    assert run["sent"] == [
        {"url": "/v1/meta", "method": "GET", "authorization": "Bearer wrong-token"},
        {"url": "/v1/meta", "method": "GET", "authorization": "Bearer token-one"},
    ]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_network_failure_at_sign_in_never_stores_the_token(meta):
    run = run_session([{"op": "signIn", "token": "token-one"}, {"op": "signIn", "token": "token-one"}], [REJECT, meta["200"]])
    failed, retried = run["steps"]
    assert failed["result"] == {"kind": "network", "message": "The server could not be reached. Try signing in again."}
    assert failed["stored"] is None and failed["state"] == "signed-out" and failed["bar"] != SIGNED_IN
    assert retried["result"]["kind"] == "ok" and retried["bar"] == SIGNED_IN


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_stored_token_is_checked_on_load(meta):
    """A token stored by an earlier page or before the server's tokens changed is never shown as
    signed in until the server accepts it again."""
    stale = run_session([{"op": "state"}, {"op": "check"}], [meta["401"]], seed={"northline-token": "stale-token"})
    before, after = stale["steps"]
    assert before["state"] == "unchecked" and before["bar"] != SIGNED_IN
    assert after["result"]["kind"] == "unauthorized" and after["result"]["message"] == stale["messages"]["invalidToken"]
    assert after["stored"] is None and after["state"] == "signed-out" and after["place"] == "bar"
    assert stale["sent"] == [{"url": "/v1/meta", "method": "GET", "authorization": "Bearer stale-token"}]

    good = run_session([{"op": "check"}], [meta["200"]], seed={"northline-token": "token-one"})
    assert good["steps"][0]["state"] == "signed-in" and good["steps"][0]["bar"] == SIGNED_IN

    # server down on load: the token is kept but not signed in; Retry checks again
    down = run_session(
        [{"op": "check"}, {"op": "ask", "question": QUESTION}, {"op": "check"}],
        [REJECT, meta["200"]],
        seed={"northline-token": "token-one"},
    )
    failed, ask, retry = down["steps"]
    assert failed["result"] == {"kind": "network", "message": down["messages"]["signinNetwork"]}
    assert failed["stored"] == "token-one" and failed["state"] == "unchecked" and failed["bar"] == "Not signed in."
    assert ask["result"]["kind"] == "signin" and ask["sent"] == 1  # nothing sent before an accepted check
    assert retry["state"] == "signed-in" and retry["bar"] == SIGNED_IN

    # a stored token that breaks the rule is dropped without a request
    bad = run_session([{"op": "check"}], [], seed={"northline-token": "caf\u00e9"})
    assert bad["steps"][0]["stored"] is None and bad["sent"] == []
    assert bad["steps"][0]["result"]["message"] == bad["messages"]["badCharacters"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_ask_after_the_token_stops_working_then_signing_in_again(ask_client, meta):
    """A 401 on Ask (the server's tokens changed after sign-in) clears the token; its message
    goes to the sign-in bar only. The 401 and the answer are the real server's responses."""
    unauthorized = ask_client.post("/v1/ask", json={"question": QUESTION}, headers=WRONG)
    answer = ask_client.post("/v1/ask", json={"question": QUESTION}, headers=T1)
    assert unauthorized.status_code == 401 and answer.status_code == 200
    run = run_session(
        [
            {"op": "check"},
            {"op": "ask", "question": QUESTION},
            {"op": "ask", "question": QUESTION},
            {"op": "signIn", "token": "token-one"},
            {"op": "ask", "question": QUESTION},
        ],
        [meta["200"], recorded(unauthorized), meta["200"], recorded(answer)],
        seed={"northline-token": "revoked-token"},
    )
    loaded, rejected, unsent, signed_in, right = run["steps"]
    assert loaded["state"] == "signed-in"
    assert rejected["result"] == {"kind": "unauthorized", "status": 401, "message": run["messages"]["invalidToken"]}
    assert rejected["place"] == "bar" and rejected["stored"] is None and rejected["bar"] != SIGNED_IN
    assert unsent["result"]["kind"] == "signin" and unsent["place"] == "bar" and unsent["sent"] == 2
    assert signed_in["state"] == "signed-in"
    assert right["result"]["kind"] == "ok" and right["result"]["conversation_id"] == answer.json()["conversation_id"]
    assert "Alpha ranks first." in right["result"]["html"]
    assert [(s["url"], s["authorization"]) for s in run["sent"]] == [
        ("/v1/meta", "Bearer revoked-token"),
        ("/v1/ask", "Bearer revoked-token"),
        ("/v1/meta", "Bearer token-one"),
        ("/v1/ask", "Bearer token-one"),
    ]
    assert run["left"] == 0


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_csv_after_the_token_stops_working_then_signing_in_again(api_client, meta):
    url = "/v1/rankings/winter.csv?region=midwest"
    unauthorized = api_client.get(url, headers=WRONG)
    csv_resp = api_client.get(url, headers=T1)
    assert unauthorized.status_code == 401 and csv_resp.status_code == 200
    run = run_session(
        [{"op": "check"}, {"op": "csv", "url": url}, {"op": "signIn", "token": "token-one"}, {"op": "csv", "url": url}],
        [meta["200"], recorded(unauthorized), meta["200"], recorded(csv_resp)],
        seed={"northline-token": "revoked-token"},
    )
    _, rejected, _, right = run["steps"]
    assert rejected["result"]["kind"] == "unauthorized" and rejected["place"] == "bar" and rejected["stored"] is None
    assert right["result"]["kind"] == "ok" and right["result"]["text"] == csv_resp.text
    assert right["result"]["name"].endswith(".csv")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_token_that_is_not_visible_ascii_is_never_sent():
    """A Hebrew-layout token made fetch throw before sending (shown as a network error) and an
    accented one got a 500; both stayed stored. Now neither is stored or sent."""
    steps = [{"op": "signIn", "token": t} for t in ("\u05d8\u05d5\u05e7\u05df", "caf\u00e9", "demo\u2011token", "has space", "")]
    steps += [{"op": "ask", "question": QUESTION}, {"op": "csv", "url": "/v1/rankings/winter.csv"}]
    run = run_session(steps, [])
    msgs = run["messages"]
    assert [s["result"]["message"] for s in run["steps"][:4]] == [msgs["badCharacters"]] * 4
    assert run["steps"][4]["result"]["message"] == msgs["signin"]
    assert all(s["result"]["kind"] == "signin" and s["stored"] is None and s["bar"] != SIGNED_IN for s in run["steps"])
    assert run["sent"] == []


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_each_failure_gets_its_own_message_under_the_question_and_keeps_the_token(ask_client, meta):
    """Only a failed connection says the server could not be reached; other errors show the
    server's message, or the HTTP status when the body is not JSON."""
    empty = ask_client.post("/v1/ask", json={"question": ""}, headers=T1)  # a real 400
    assert empty.status_code == 400 and empty.json()["error"]
    plain_500 = {"status": 500, "headers": {"content-type": "text/plain; charset=utf-8"}, "body": "Internal Server Error"}
    not_json = {"status": 200, "headers": {"content-type": "application/json"}, "body": "<html>proxy page</html>"}
    run = run_session(
        [{"op": "signIn", "token": "token-one"}]
        + [{"op": "ask", "question": QUESTION}] * 4
        + [{"op": "csv", "url": "/v1/rankings/winter.csv"}] * 2,
        [meta["200"], recorded(empty), plain_500, REJECT, not_json, plain_500, REJECT],
    )
    msgs = run["messages"]
    results = [s["result"] for s in run["steps"][1:]]
    assert results == [
        {"kind": "error", "status": 400, "message": empty.json()["error"]},
        {"kind": "error", "status": 500, "message": "The server returned an error (HTTP 500)."},
        {"kind": "network", "message": "The server could not be reached."},
        {"kind": "error", "status": 200, "message": msgs["unreadable"]},
        {"kind": "error", "status": 500, "message": "The server returned an error (HTTP 500)."},
        {"kind": "network", "message": "The server could not be reached."},
    ]
    assert {s["place"] for s in run["steps"][1:]} == {"log"}
    assert all(s["stored"] == "token-one" and s["bar"] == SIGNED_IN for s in run["steps"])  # only a 401 clears it


# ---------------------------------------------------------------- one question at a time (D55)

LOCK_JS = r"""
const ui = require(APP);
(async () => {
  const states = [];
  const lock = ui.createAskLock((b) => states.push(b));
  let release;
  let starts = 0;
  const first = lock.run(() => { starts += 1; return new Promise((r) => { release = r; }); });
  await Promise.resolve();
  const busyWhileRunning = lock.busy();
  const second = lock.run(() => { starts += 1; return Promise.resolve("second"); });  // a double click
  release({ kind: "unauthorized" });
  const firstResult = await first;
  const busyAfter = lock.busy();
  const third = await lock.run(() => Promise.resolve({ kind: "ok" }));
  let rejected = null;
  try { await lock.run(() => Promise.reject(new Error("boom"))); } catch (e) { rejected = e.message; }
  process.stdout.write(JSON.stringify({ states, starts, busyWhileRunning, second, firstResult, busyAfter, third, rejected, busyEnd: lock.busy() }));
})();
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d55_ask_lock_sends_one_question_at_a_time():
    """A second start while a question runs is ignored; any outcome (here a 401) releases the lock."""
    script = LOCK_JS.replace("APP", json.dumps(str(APP_JS)))
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert out["starts"] == 1 and out["second"] is None and out["busyWhileRunning"] is True
    assert out["firstResult"] == {"kind": "unauthorized"} and out["busyAfter"] is False
    assert out["third"] == {"kind": "ok"}
    assert out["rejected"] == "boom" and out["busyEnd"] is False  # a failure releases it too
    assert out["states"] == [True, False, True, False, True, False]


def test_d55_page_disables_ask_while_a_question_runs(api_client):
    """The page sends questions through the lock, disables Ask and New conversation while busy,
    shows "Working on it..." in the question's card, and respects reduced motion."""
    html = api_client.get("/").text
    assert "Northline.createAskLock(" in html and "lock.run(function () { return session.ask(q, conversationId); })" in html
    assert "askButton.disabled = busy;" in html and "newButton.disabled = busy;" in html
    assert "if (lock.busy()) return;" in html
    assert 'class="pending" role="status">Working on it...' in html and 'entry.querySelector(".pending").remove();' in html
    assert "prefers-reduced-motion" in html and 'aria-live="polite"' in html
    assert "http://" not in html and "https://" not in html  # nothing loaded from the internet


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d55_rank_chips_score_bars_and_coverage(api_client):
    """Every rank gets the same neutral chip (rank 1 filled); the score bar's width is the score
    itself (0 to 1), hidden from screen readers; a figure's coverage (n/m) follows its value."""
    data = api_client.get("/v1/rankings/winter", headers=T1).json()
    html = render_ranking(data)
    for row in data["rows"]:
        cells = _row(html, row["hub_id"])
        chip = '<span class="rank first">1</span>' if row["rank"] == 1 else f'<span class="rank">{row["rank"]}</span>'
        assert chip in cells
        width = max(0.0, min(1.0, row["score"])) * 100
        assert f'<div class="score">{row["score"]:.4f}</div><div class="bar" aria-hidden="true"><span style="width:{width:.1f}%"></span></div>' in cells
        for f in row["figures"]:
            if f["value"] is not None and f.get("coverage"):
                c = f["coverage"]
                assert f'{f["value"]:.2f}' in cells and f'<span class="cov">({c["seasons_used"]}/{c["seasons_total"]})</span>' in cells
    assert html.count('class="rank first"') == sum(1 for r in data["rows"] if r["rank"] == 1)


def _questions(path: Path) -> set[str]:
    import tomllib

    cases = tomllib.loads(path.read_text())["cases"]
    return {s["question"] for c in cases for s in c.get("steps", [])} | {c["question"] for c in cases if "question" in c}


EVALS = Path(__file__).resolve().parents[2] / "evals" / "live"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d55_example_questions_are_danas_from_the_fixed_set(api_client):
    """The empty page offers Dana's questions verbatim from the fixed live set, none from the
    held-out set; each is a chip that fills the box, and the page never sends from a chip."""
    script = f"const ui = require({json.dumps(str(APP_JS))}); process.stdout.write(JSON.stringify([ui.EXAMPLES, ui.renderExamples()]));"
    examples, html = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)
    fixed, holdout = _questions(EVALS / "questions.toml"), _questions(EVALS / "holdout.toml")
    assert len(examples) == 5 and set(examples) <= fixed and not set(examples) & holdout
    for q in examples:
        assert f'<button type="button" class="chip" data-fill="{q}">{q}</button>' in html
    page = api_client.get("/").text
    assert 'id="empty"' in page and "Northline.renderExamples()" in page
    handler = page.split('ev.target.closest("button.chip")', 1)[1].split("});", 1)[0]
    assert 'question.value = chip.getAttribute("data-fill");' in handler and "question.focus();" in handler
    assert "submit" not in handler and "session.ask" not in handler  # a chip never sends
    assert page.count("showEmpty();") >= 3  # shown again after New conversation or an unanswered question


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d55_trust_badge_says_what_the_guard_did(make_ask_client):
    """A model answer says how many numbers the guard found in the results, from the guard
    fields the API returns; a template answer keeps its fixed-rules note and gets no count."""
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, _ = make_ask_client(turns)
    answer = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    assert answer["narrative_source"] == "model" and answer["guard"]["numbers_checked"] == 0
    html = render(answer)
    assert '<p class="meta source-note trust">Written by the model; no numbers to check</p>' in html

    for n in (1, 14):
        shown = dict(answer, guard=dict(answer["guard"], numbers_checked=n))
        badge = f'<p class="meta source-note trust">{n} number{"" if n == 1 else "s"} in this text, each found in the results</p>'
        assert badge in render(shown)

    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha has 99 days.")]
    client, _, _ = make_ask_client(turns)
    replaced = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    assert replaced["narrative_source"] == "template"
    html = render(replaced)
    assert "The model's text was not used (it named a number not found in the results)." in html and "trust" not in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d55_d59_ask_next_shows_the_answers_follow_ups_and_nothing_else(make_ask_client):
    """The page shows the API's follow_ups as chips, in order, and computes none itself (D59); the
    rule is tested on the server (tests/eval/test_follow_ups.py)."""
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, _ = make_ask_client(turns)
    answer = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()

    def chips(a: dict) -> list[str]:
        html = render(a)
        if "followups" not in html:
            return []
        group = html.split('<div class="followups" role="group" aria-label="Suggested follow-ups">', 1)[1].split("</div></div>", 1)[0]
        return re.findall(r'<button type="button" class="chip" data-fill="([^"]*)">', group)

    assert answer["follow_ups"] and chips(answer) == answer["follow_ups"]
    assert chips(dict(answer, follow_ups=["Only this?"])) == ["Only this?"]  # not rebuilt from the ranking
    assert chips(dict(answer, follow_ups=[])) == []


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d55_summary_strip_comes_from_the_main_ranking(make_ask_client):
    """A ranking answer opens with rank 1 and its score (and any tie), hubs ranked of all hubs,
    the window and the data-as-of date, all from the result; other answers get no strip."""
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, _ = make_ask_client(turns)
    answer = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    data = answer["results"][0]["data"]
    first, n_ranked, n_all = data["rows"][0], len(data["rows"]), len(data["rows"]) + len(data["not_ranked"])
    html = render(answer)
    strip = html.split('<dl class="summary">', 1)[1].split("</dl>", 1)[0]
    assert html.index('<dl class="summary">') < html.index('<div class="narrative">')  # first in the card
    assert f'<dt>Rank 1</dt><dd>{first["hub_name"]}<span class="tile-sub">{first["score"]:.4f}</span></dd>' in strip
    assert f"<dt>Hubs ranked</dt><dd>{n_ranked} of {n_all}</dd>" in strip and n_ranked < n_all
    winter = data["parameters_used"]["time_windows"]["winter"]["label"]
    assert f'<dt>Window</dt><dd><span class="win">{winter}<span class="tile-sub">winters</span></span></dd>' in strip
    assert f"<dt>Data as of</dt><dd>{data['data_as_of']}</dd>" in strip

    second = data["rows"][1]
    tied = dict(data, rows=[dict(first, tied_with=[second["hub_id"]])] + data["rows"][1:])
    html = render(dict(answer, results=[{"kind": "ranking", "data": tied}]))
    assert f'{first["score"]:.4f}, tied with {second["hub_name"]}</span>' in html

    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("decline", {"reason": "investment", "offer_evidence": ["golf"]})])])
    assert "summary" not in render(client.post("/v1/ask", json={"question": "Should we invest in Golf?"}, headers=T1).json())


def test_fix_round_question_box_is_pinned_at_every_width_from_the_first_view(api_client):
    """Item 1, reversing the wide-screens-only pin: the page is one full-height column, the
    welcome fills the space above the box, so the box is at the bottom from the first view and
    does not jump when the first answer arrives; on phones it is compact (field and Ask on one
    row, New conversation in the header row). Scroll padding keeps focus clear of the box."""
    html = api_client.get("/").text
    assert html.index('id="log"') < html.index('<div class="composer">') < html.index('id="ask"') < html.index('id="disclosure"')
    style = html.split("<style>", 1)[1].split("</style>", 1)[0]
    base = style.split("@media", 1)[0]
    assert ".composer { position: sticky; bottom: 0;" in base and "scroll-padding-bottom:" in base
    assert "min-height: 100dvh; display: flex; flex-direction: column;" in base
    assert "main.wrap { flex: 1 0 auto; display: flex; flex-direction: column;" in base
    assert "\n  .empty { flex: 1 0 auto; display: flex; flex-direction: column; justify-content: center;" in style
    phone = "".join(b.split("\n  }", 1)[0] for b in style.split("@media (max-width: 640px) {")[1:])
    assert ".ask { flex-wrap: nowrap;" in phone



@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_tagline_disclosure_and_placeholders(api_client):
    """Items 5 and 6: the header has a one-line tagline; the disclosure sentence (FR-010) is a
    permanent line under the box (once: a second copy in the welcome was on screen with it);
    the placeholder invites a first question, then a follow-up."""
    html = api_client.get("/").text
    disclosure, placeholders, welcome = node_eval("[ui.DISCLOSURE, ui.PLACEHOLDERS, ui.renderExamples()]")
    assert disclosure.startswith("Answers come from stored NOAA data with a fixed ranking method.")
    assert "checked against them." in disclosure
    assert '<p class="meta intro">Weather risk at Northline\'s freight hubs, from stored NOAA data</p>' in html
    assert "Answers come from stored NOAA data" not in html.split("<header", 1)[1].split("</header>", 1)[0]
    assert 'document.getElementById("disclosure").textContent = Northline.DISCLOSURE;' in html
    assert disclosure not in welcome
    assert placeholders == {"empty": "Ask about a hub, a region or a hazard...", "emptyPhone": "Ask about a hub or hazard...",
                            "followUp": "Ask a follow-up or a new question...", "followUpPhone": "Ask a follow-up..."}
    assert f'placeholder="{placeholders["empty"]}"' in html
    assert "question.placeholder = started ? (phone.matches ? P.followUpPhone : P.followUp) : (phone.matches ? P.emptyPhone : P.empty);" in html


ABORT_JS = r"""
const ui = require(APP);
const store = new Map([["northline-token", "demo-token"]]);
const storage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
const timers = [];
const sent = [];
function fakeFetch(url, init) {
  sent.push({ url: url, signal: !!init.signal });
  if (url === "/v1/meta") return Promise.resolve(new Response("{}", { status: 200 }));
  if (FAST) return Promise.resolve(new Response(JSON.stringify(ANSWER), { status: 200, headers: { "Content-Type": "application/json" } }));
  // a server that never answers: only the page's abort ends the request
  return new Promise((_, reject) => init.signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
}
const session = ui.createSession({
  fetch: fakeFetch, storage: storage,
  setTimeout: (fn, ms) => { timers.push({ fn: fn, ms: ms, cleared: false }); return timers.length - 1; },
  clearTimeout: (id) => { timers[id].cleared = true; },
});
(async () => {
  await session.check();
  const pending = session.ask("Which hubs are worst in winter?", null);
  await new Promise((r) => setImmediate(r));
  const armed = timers.map((t) => t.ms);
  if (!FAST) timers.forEach((t) => t.fn());
  const r = await pending;
  process.stdout.write(JSON.stringify({ result: { kind: r.kind, message: r.message || null }, armed: armed,
    cleared: timers.map((t) => t.cleared), sent: sent, slow: ui.SLOW_AFTER_MS, limit: ui.ASK_TIMEOUT_MS,
    slowText: ui.MESSAGES.slow }));
})();
"""


def run_abort(fast: bool) -> dict:
    answer = {"conversation_id": "c1", "narrative": "x", "results": []}
    script = (ABORT_JS.replace("APP", json.dumps(str(APP_JS))).replace("FAST", json.dumps(fast))
              .replace("ANSWER", json.dumps(answer)))
    return json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d57_the_page_stops_waiting_after_75_s_with_a_message():
    """D57: the server answers within its 60 s budget; a request still open at 75 s is aborted,
    the user is told to try again, and the ask lock is released (the promise settles)."""
    out = run_abort(fast=False)
    assert out["limit"] == 75000 and out["armed"] == [75000]
    assert out["sent"][-1] == {"url": "/v1/ask", "signal": True}
    assert out["result"] == {"kind": "timeout", "message": "No answer after 75 seconds, so the page stopped waiting. Please try again."}


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d57_a_normal_answer_clears_the_abort_timer():
    out = run_abort(fast=True)
    assert out["result"]["kind"] == "ok" and out["cleared"] == [True]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d57_the_pending_line_says_when_it_is_taking_longer():
    out = run_abort(fast=True)
    assert out["slow"] == 15000 and out["slowText"] == "Taking longer than usual..."
    html = APP_JS.with_name("index.html").read_text()
    assert "Northline.SLOW_AFTER_MS" in html and "Northline.MESSAGES.slow" in html and "clearTimeout(slow)" in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d32_amended_changed_line_only_for_the_same_question_type():
    """Demo review: the Denver lookup after a ranking listed eight 'changed' parameters (question
    type, ranking, region, ...). Across question types the line says nothing useful; within one
    type (a ranking follow-up) it stays."""
    base = {"conversation_id": "c", "narrative": "x", "narrative_source": "template", "results": [], "notices": []}
    across = render({**base, "changed": ["exclude_hazards", "group", "hub_id", "measures", "region", "tool", "window", "year"]})
    assert "Changed from the previous answer" not in across
    same = render({**base, "changed": ["exclude_hazards"]})
    assert '<p class="meta changed">Changed from the previous answer: excluded hazards</p>' in same



@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_parameters_use_names_and_say_equal_weights_once(api_client):
    """Items 11 and 12: 'Ranking: winter' and region hub ids became names; seven '(0.1429)' became
    one 'equal weights, 1/7 each (0.1429)'; unequal weights keep a value per measure."""
    data = api_client.get("/v1/rankings/all", headers=T1).json()
    names = {h["hub_id"]: h["hub_name"] for h in data["rows"] + data["not_ranked"]}
    html = render_ranking(data)
    assert "<li>Ranking: All-hazards</li>" in html
    assert "<li>Region: All hubs: " + ", ".join(names[h] for h in data["parameters_used"]["region"]["hubs"]) + "</li>" in html
    n = len(data["parameters_used"]["measures"])
    w = data["parameters_used"]["measures"][0]["weight"]
    assert f" - equal weights, 1/{n} each ({w:.4f})</li>" in html and html.count(f"({w:.4f})") == 1
    one = render_ranking(api_client.get("/v1/rankings/hurricane", headers=T1).json())
    assert "<li>Ranking: Hurricane only</li>" in one and "<li>Measures and weights: Hurricanes (1.0000)</li>" in one
    data["parameters_used"]["measures"][0]["weight"] = 0.5
    assert "Measures and weights: " in render_ranking(data)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_explanation_heading_names_the_ranking(make_ask_client):
    """'Explaining the all ranking' read as a typo; the page uses the narrative's names."""
    client, _, _ = make_ask_client([
        ScriptedTurn(tool_calls=[("explain_ranking", {"hub_id": "alpha", "group": "all"})]), ScriptedTurn(text="Alpha leads."),
    ])
    answer = client.post("/v1/ask", json={"question": "Why is Alpha first?"}, headers=T1).json()
    html = render(answer)
    assert "<h3>Explaining the all-hazards ranking for all hubs</h3>" in html, re.findall(r"<h3>Explaining[^<]*", html)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_office_gap_months_are_folded_with_the_summary_visible(make_ask_client):
    """Item 7: Miami vs Houston listed every month without records in one paragraph. The summary
    (office, N of M months, 0 not confirmed) stays visible (FR-012); the months with their usual
    counts (D35) are in a <details> fold, all of them still in the page."""
    turns = [ScriptedTurn(tool_calls=[("compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["ice"]})]),
             ScriptedTurn(text="Here they are side by side.")]
    client, _, _ = make_ask_client(turns)
    answer = client.post("/v1/ask", json={"question": "Alpha vs Bravo for ice"}, headers=T1).json()
    gaps = [f["coverage"]["office_gaps"] for m in answer["results"][0]["data"]["measures"] for f in m["figures"]
            if f["coverage"] and f["coverage"].get("office_gaps")]
    assert gaps, "the fixture has an FXA gap month"
    html = render(answer)
    g = gaps[0]
    visible = html.split('<details class="gap-months">', 1)[0]
    assert f"NWS office FXA has no records in {len(g['months'])} of {g['months_in_window']} months; missing or quiet, so a 0 there is not confirmed." in visible
    fold = html.split('<details class="gap-months"><summary>Show the month</summary>', 1)[1].split("</details>", 1)[0]
    for m in g["months"]:
        assert m in fold
    assert "context, not proof" in fold


REAL_CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_decision_numbers_become_plain_words_and_small_refs():
    """Item 10 (option B, page only): 'Our decision D3' and '(decision D16)' meant nothing to a
    reader. Every real config source and the D16 location note read in plain words, and every
    D number they carry is still on the page as a small reference."""
    from northline.config import load_config

    cfg = load_config(REAL_CONFIG)
    texts = [m.source for m in cfg.measures] + [
        "The station is in DuPage County; storm event records are for Cook County, the county containing the city center (decision D16)."
    ]
    out = node_eval("[" + ",".join(f"ui.plainRefs({json.dumps(t)})" for t in texts) + "]")
    for text, html in zip(texts, out):
        words = re.sub(r"<span class=\"ref\"[^>]*>D\d+</span>", "", html)
        assert "decision" not in words.lower() and not re.search(r"\bD\d+\b", words), html
        for ref in set(re.findall(r"\bD\d+\b", text)):
            assert f'<span class="ref" title="Decision {ref} in docs/decisions.md">{ref}</span>' in html, (ref, html)
    assert out[-1].startswith("The station is in DuPage County; storm event records are for Cook County, the county containing the city center. <span")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_sources_lead_with_the_measures_rule(api_client):
    from northline.config import load_config

    real = {m.id: m for m in load_config(REAL_CONFIG).measures}
    data = api_client.get("/v1/rankings/winter", headers=T1).json()
    for m in data["parameters_used"]["measures"]:
        m["label"], m["source"] = real[m["id"]].label, real[m["id"]].source
    html = render_ranking(data)
    assert ("<li>Cold days (days with a low of 0 F or below): our choice, as Northline has no formal threshold; "
            'computed from NOAA GHCN-Daily TMIN. <span class="ref" title="Decision D3 in docs/decisions.md">D3</span></li>') in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_wide_tables_fade_and_say_they_scroll(api_client):
    """Item 8: on a phone the Denver figures table cut its Source column off with nothing to show
    it was there. A table wider than its box fades at the right edge until it is scrolled to the
    end, and a hint says 'Scroll sideways for all columns'; a table that fits shows neither."""
    states = node_eval("[ui.tableState(900, 358, 0), ui.tableState(900, 358, 542), ui.tableState(358, 358, 0), ui.tableState(358.5, 358, 0)]")
    assert states == [
        {"overflows": True, "atEnd": False}, {"overflows": True, "atEnd": True},
        {"overflows": False, "atEnd": True}, {"overflows": False, "atEnd": True},
    ]
    html = render_ranking(api_client.get("/v1/rankings/winter", headers=T1).json())
    assert '<div class="table-box"><div class="table-frame"><div class="table-wrap" role="region" aria-label="Ranking table" tabindex="0">' in html
    assert '<p class="scroll-hint" aria-hidden="true">Scroll sideways for all columns</p></div>' in html
    page = api_client.get("/").text
    assert 'entry.querySelectorAll(".table-box").forEach(markTable);' in page and 'window.addEventListener("resize"' in page
    assert ".table-box.overflows:not(.at-end) .table-frame::after { opacity: 1; }" in page
    assert ".table-box.overflows:not(.at-end) .scroll-hint { display: block; }" in page


def test_fix_round_summary_strip_is_a_list_on_phones(api_client):
    """Item 8: at 390 px the strip's Window value broke over three lines; under 640 px the strip
    is one label/value row per fact."""
    page = api_client.get("/").text
    phone = page.split("/* item 8: on a phone the strip", 1)[1].split("\n  }", 1)[0]
    assert ".summary { grid-template-columns: minmax(0, 1fr); }" in phone and "justify-content: space-between" in phone


def test_fix_round_favicon_is_the_header_mark(api_client):
    """Item 9: the browser asked for a tab icon and got a 404. The page links /favicon.svg, served
    without a token like the page itself; it is the header's mark (same shapes and colour)."""
    html = api_client.get("/").text
    assert '<link rel="icon" href="/favicon.svg" type="image/svg+xml">' in html
    icon = api_client.get("/favicon.svg")
    assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/svg+xml")
    for shape in ('<rect width="28" height="28" rx="6" fill="#2563eb"/>', '<path d="M14 5.5 20 17l-6-3.2L8 17z" fill="#fff"/>'):
        assert shape in icon.text and shape in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_copy_answer_copies_the_text_and_its_data_as_of_line(make_ask_client, api_client):
    """Each answer has a Copy answer button; it copies the answer text with its data-as-of line,
    so a pasted answer still says how current it is. A plain-http page copies without the
    clipboard API (it needs a secure context)."""
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]),
                                    ScriptedTurn(text="Alpha ranks first.")])
    answer = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    text = f"Alpha ranks first.\n\nData as of {answer['data_as_of']}, snapshot {answer['snapshot_id']}"
    assert node_eval(f"ui.copyText({json.dumps(answer)})") == text
    html = render(answer)
    assert html.count('<button type="button" class="copy">Copy answer</button>') == 1 and html.count("Alpha ranks first.") == 1
    page = api_client.get("/").text
    assert 'entry.querySelector("button.copy").copyText = Northline.copyText(r.body);' in page
    assert 'ev.target.closest("button.copy")' in page and "copy(btn.copyText)" in page
    assert "navigator.clipboard && window.isSecureContext" in page and 'document.execCommand("copy")' in page


def test_fix_round_2_a_new_question_scrolls_to_the_top_above_the_box(api_client):
    """Item 1 (browser review of ac19d36): after an answer, the new turn sat behind the pinned box,
    because a turn holding only the question and 'Working on it...' could not scroll to the top.
    The newest turn is at least the viewport minus the box, so the question can sit near the top
    and the answer fill the space above the box; the box's real height (disclosure line included)
    is measured and used for the scroll padding."""
    html = api_client.get("/").text
    style = html.split("<style>", 1)[1].split("</style>", 1)[0]
    assert "html { --box-h: 140px; scroll-padding-bottom: calc(var(--box-h) + 16px); }" in style
    assert ".turn:last-child { min-height: calc(100vh - var(--box-h) - 40px); min-height: calc(100dvh - var(--box-h) - 40px); }" in style
    assert "scroll-padding-bottom: 1" not in style  # no fixed guesses left
    assert 'document.documentElement.style.setProperty("--box-h", Math.ceil(composer.getBoundingClientRect().height) + "px");' in html
    assert "new ResizeObserver(measureBox).observe(composer);" in html
    assert 'div.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });' in html


def test_typing_in_the_question_field_never_scrolls_the_page(api_client):
    """Browser finding on 3293ba5: with answers on the page and the view scrolled up, every key in
    the question field (letters, Space, Backspace) scrolled the page down by 70 px at 1440 and 63
    px at 390. The scroll padding that keeps focus clear of the pinned box covered the field
    itself, so the browser scrolled to bring the caret above it, and the sticky box moved with the
    page. While focus is in the box the padding is 0, at every width; focus in the answers keeps
    it. Nothing listens to keys or input to scroll."""
    html = api_client.get("/").text
    style = html.split("<style>", 1)[1].split("</style>", 1)[0]
    rule = "html:has(.composer :focus) { scroll-padding-bottom: 0; }"
    base = style.split("@media", 1)[0]
    assert rule in base  # outside any media query, so at every width
    assert "html { --box-h: 140px; scroll-padding-bottom: calc(var(--box-h) + 16px); }" in base
    script = html.split("<script>", 1)[1] if "<script>" in html else html.split("</style>", 1)[1]
    for listener in ('"keydown"', '"keyup"', '"keypress"', '"input"', '"beforeinput"'):
        assert listener not in script and listener not in APP_JS.read_text(), listener



def test_fix_round_2_scroll_hint_goes_once_the_table_is_scrolled_to_its_end(api_client):
    """Item 3: the hint stayed after the table was scrolled to its end; it now follows the fade."""
    style = api_client.get("/").text.split("<style>", 1)[1].split("</style>", 1)[0]
    hint_rules = [line.strip() for line in style.splitlines() if ".scroll-hint" in line and "display: block" in line]
    assert hint_rules == [".table-box.overflows:not(.at-end) .scroll-hint { display: block; }  /* gone once scrolled to the end, like the fade */"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_2_comparison_stacks_on_phones_with_every_figure(make_ask_client, api_client):
    """Item 2: at 390 px the comparison's hub columns were one or two words wide and the second
    was cut off. Under 640 px the same table stacks: one block per measure, one block per hub
    labelled with its name, holding the figure, coverage, office gaps and records. Table roles
    keep the semantics when the cells become blocks."""
    turns = [ScriptedTurn(tool_calls=[("compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["ice"]})]),
             ScriptedTurn(text="Here they are side by side.")]
    client, _, _ = make_ask_client(turns)
    answer = client.post("/v1/ask", json={"question": "Alpha vs Bravo for ice"}, headers=T1).json()
    html = render(answer)
    assert '<table class="compare-table" role="table">' in html
    row = re.search(r'<tr data-measure="ice_storms" role="row">(.*?)</tr>', html).group(1)
    assert row.startswith('<th role="rowheader" scope="row" class="measure"')
    assert '<td role="cell" class="window" data-label="Window">' in row and '<td role="cell" class="highest" data-label="Highest">' in row
    for hub_id, name in (("alpha", "Alpha"), ("bravo", "Bravo")):
        cell = re.search(rf'<td data-hub="{hub_id}" role="cell" class="hub-cell" data-label="{name}">(.*?)</td>', row).group(1)
        assert '<div class="coverage">' in cell
    style = api_client.get("/").text.split("<style>", 1)[1].split("</style>", 1)[0]
    phone = style.split("/* fix round 2, item 2:", 1)[1].split("\n  }\n", 1)[0]
    assert ".compare-table, .compare-table tbody, .compare-table tr, .compare-table th.measure, .compare-table td { display: block; width: auto; }" in phone
    assert ".compare-table td.hub-cell::before { content: attr(data-label); display: block;" in phone


def test_fix_round_2_row_header_cells_follow_the_table_rules(api_client):
    """The comparison's measure cell became a row header (th): the last row's border and the row
    hover must cover it like a td, or a stray line shows under the last measure."""
    style = api_client.get("/").text.split("<style>", 1)[1].split("</style>", 1)[0]
    assert "tbody tr:last-child td, tbody tr:last-child th { border-bottom: 0; }" in style
    assert "tbody tr:hover td, tbody tr:hover th { background: var(--subtle); }" in style



def test_fix_round_2_new_conversation_stays_in_the_box_on_phones(api_client):
    """Item 4: on a phone New conversation was only in the header, which scrolls away. The box's
    own button stays, as a small "+" icon whose accessible name is still "New conversation"; the
    empty-page placeholder is shorter on a phone so it still fits beside it."""
    html = api_client.get("/").text
    assert '<button type="button" id="new" aria-label="New conversation" title="New conversation">New conversation</button>' in html
    style = html.split("<style>", 1)[1].split("</style>", 1)[0]
    phone = "".join(b.split("\n  }", 1)[0] for b in style.split("@media (max-width: 640px) {")[1:])
    assert ".ask #new { display: none; }" not in style
    assert ".ask #new { flex: none; width: 40px; padding: 0; justify-content: center; font-size: 0; }" in phone
    assert '.ask #new::before { content: "+";' in phone
    assert 'var phone = window.matchMedia("(max-width: 640px)");' in html
    assert "(phone.matches ? P.emptyPhone : P.empty)" in html and "(phone.matches ? P.followUpPhone : P.followUp)" in html
    assert "showEmpty();  // the placeholder for this width from the first view" in html
    assert html.index('id="ask-button"') < html.index('id="new"')  # the "+" follows Ask, as in the tab order



@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_2_two_windows_sit_on_separate_lines_in_the_strip(api_client):
    """An all-hazards ranking has two windows (calendar years and winters). On a phone the strip's
    sub-labels are inline, and the two windows ran together: "1996 to 2025 calendar years1996-97
    to 2025-26 winters". Each window is now its own block, so each starts on a new line at
    every width; the phone rules do not make it inline again."""
    data = api_client.get("/v1/rankings/all", headers=T1).json()
    windows = data["parameters_used"]["time_windows"]
    assert set(windows) == {"calendar_year", "winter"}
    strip = node_eval(f"ui.summaryStrip({json.dumps(data)})")
    tile = strip.split("<dt>Window</dt><dd>", 1)[1].split("</dd>", 1)[0]
    expected = "".join(
        f'<span class="win">{w["label"]}<span class="tile-sub">{"winters" if k == "winter" else "calendar years"}</span></span>'
        for k, w in windows.items()
    )
    assert tile == expected and tile.count('<span class="win">') == 2
    style = api_client.get("/").text.split("<style>", 1)[1].split("</style>", 1)[0]
    assert ".tile .win { display: block; }" in style
    phone = "".join(b.split("\n  }", 1)[0] for b in style.split("@media (max-width: 640px) {")[1:])
    assert ".tile .win" not in phone and "span.win" not in phone  # still a block on a phone


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_2_ranking_stacks_into_cards_on_phones(api_client):
    """Independent check at 390 px: each Hub cell was crowded (rows about 250 px), the score was cut
    off at the right edge and the figures needed sideways scrolling. Under 640 px the same table
    stacks into one card per hub, nothing folded: rank and hub with its station line, then the
    score and each measure as a labelled row, then the notes. Wider screens keep the table."""
    data = api_client.get("/v1/rankings/all", headers=T1).json()
    html = render_ranking(data)
    assert '<table class="rank-table" role="table">' in html
    for row in data["rows"]:
        tr = _row(html, row["hub_id"])
        assert tr.startswith(' role="row"><td role="cell" class="rank-cell">') or ' role="row"><td role="cell" class="rank-cell">' in tr
        assert '<td role="cell" class="hub-cell"><span class="hub">' in tr and '<td role="cell" class="score-cell" data-label="Score">' in tr
        labels = re.findall(r'<td role="cell" class="fig" data-label="([^"]+)">', tr)
        assert labels == [f["measure_id"].replace("_", " ").capitalize() for f in row["figures"]]
        assert '<td role="cell" class="notes">' in tr
    style = api_client.get("/").text.split("<style>", 1)[1].split("</style>", 1)[0]
    phone = style.split("/* fix round 2: under 640 px the ranking stacks", 1)[1].split("\n  }\n", 1)[0]
    assert "section.ranking .rank-table tbody tr { display: grid;" in phone
    assert "section.ranking .rank-table tbody td[data-label]::before { content: attr(data-label);" in phone
    assert "section.ranking .rank-table tbody td.notes:empty { display: none; }" in phone
    assert "details" not in phone  # nothing folded (option 3)



@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_fix_round_2_explanation_stacks_into_cards_on_phones(make_ask_client, api_client):
    """At 390 px the explanation table was 475 px wide in a 322 px box. Under 640 px the same table
    stacks into one card per measure: the measure on top, then the weight and each hub's figure,
    scaled value and contribution (and the difference) as rows labelled with the hub's name."""
    client, _, _ = make_ask_client([
        ScriptedTurn(tool_calls=[("explain_ranking", {"hub_id": "alpha", "other_hub_id": "bravo", "group": "winter"})]),
        ScriptedTurn(text="Alpha is above Bravo."),
    ])
    answer = client.post("/v1/ask", json={"question": "Why is Alpha above Bravo?"}, headers=T1).json()
    html = render(answer)
    assert '<table class="explain-table" role="table">' in html
    row = re.search(r'<tr data-measure="cold_days" role="row">(.*?)</tr>', html).group(1)
    assert row.startswith('<td role="cell" class="measure" title=')
    labels = re.findall(r'<td role="cell" data-label="([^"]+)">', row)
    assert labels == ["Weight", "Alpha", "Alpha scaled", "Alpha contribution", "Bravo", "Bravo scaled", "Bravo contribution", "Difference"]
    style = api_client.get("/").text.split("<style>", 1)[1].split("</style>", 1)[0]
    phone = style.split("/* fix round 2: under 640 px the explanation stacks", 1)[1].split("\n  }\n", 1)[0]
    assert "section.explanation .explain-table tbody tr { display: block;" in phone
    assert "section.explanation .explain-table tbody td[data-label]::before { content: attr(data-label);" in phone



def test_fix_round_2_one_new_conversation_control_on_phones(api_client):
    """Live check at 390 px: during a conversation the header showed a "New conversation" text
    button while the box showed the "+", two controls for one action. The header one existed only
    for phones (hidden from 640 px up), so it is gone: the box's button is the only one, a "+"
    on a phone and "New conversation" on wider screens."""
    html = api_client.get("/").text
    assert html.count("New conversation</button>") == 1
    assert 'id="new-top"' not in html and "new-top" not in html and "body.started" not in html
    header = html.split("<header", 1)[1].split("</header>", 1)[0]
    assert "New conversation" not in header
    assert '<button type="button" id="new" aria-label="New conversation" title="New conversation">New conversation</button>' in html
    assert 'var newButton = document.getElementById("new");' in html and "newButton.disabled = busy;" in html


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d59_the_badge_is_one_true_sentence_per_reason_and_per_basis():
    """Review of aba2bc5: one combined reason could not say both why the model's text was not
    used and what the text was built from (replaced text with nothing to show said "the assistant
    could not answer"). The page now has one sentence per reason and one per basis, and every
    pair the server can send gets both, once; only a basis with results mentions results."""
    from northline.assistant.loop import ALLOWED_PAIRS, NARRATIVE_BASES, NARRATIVE_REASONS

    script = (f"const ui = require({json.dumps(str(APP_JS))}); "
              "process.stdout.write(JSON.stringify([ui.REASON_TEXT, ui.BASIS_TEXT]));")
    reasons, bases = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert sorted(reasons) == sorted(NARRATIVE_REASONS) and sorted(bases) == sorted(NARRATIVE_BASES)
    base = {"conversation_id": "c", "narrative": "Text.", "results": [], "notices": [], "changed": [], "follow_ups": [],
            "guard": {"numbers_checked": 0, "replaced": False}}
    seen = set()
    for reason, allowed in ALLOWED_PAIRS.items():
        for basis in allowed:
            html = render(dict(base, narrative_reason=reason, narrative_basis=basis,
                               narrative_source="model" if basis == "model" else "template",
                               guard=dict(base["guard"], replaced=reason == "guard_replaced")))
            badges = re.findall(r'<p class="meta source-note[^"]*">([^<]+)</p>', html)
            assert len(badges) == 1 and badges[0].strip(), (reason, basis)
            badge = badges[0]
            if reasons[reason]:
                assert badge.startswith(reasons[reason]), (reason, basis)
            if bases[basis]:
                assert badge.endswith(bases[basis]), (reason, basis)
            if basis not in ("model", "results"):
                assert "from the results" not in badge and "no results to show" in badge, (reason, basis)
            assert "could not answer" not in badge  # the old untrue wording for replaced text
            seen.add(badge)
    assert len(seen) == sum(len(b) for b in ALLOWED_PAIRS.values())  # no two pairs share a badge


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d59_the_empty_page_examples_are_the_servers():
    from northline.assistant.followups import EXAMPLE_QUESTIONS

    script = f"const ui = require({json.dumps(str(APP_JS))}); process.stdout.write(JSON.stringify(ui.EXAMPLES));"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout
    assert json.loads(out) == list(EXAMPLE_QUESTIONS)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d58_reply_has_its_own_badge_and_ask_next_buttons(make_ask_client):
    """Browser review of 0def1f0: the D58 reply said "This text was built from the results by
    fixed rules", but it has no results and the model was not asked; and its examples were only
    inline text. Now it says what it is, and its follow-ups are "Ask next" buttons (D59: as the
    first question, the empty page's examples; they fill the box, nothing is sent)."""
    from northline.assistant.followups import EXAMPLE_QUESTIONS

    client, provider, _ = make_ask_client([])
    vague = client.post("/v1/ask", json={"question": "?"}, headers=T1).json()
    assert vague["narrative_reason"] == "vague_question" and not provider.requests
    html = render(vague)
    assert "from the results" not in html
    assert ('<p class="meta source-note">This question had nothing to look up, so the model was not asked. '
            "The text is a fixed reply; there are no results to show.</p>") in html
    assert '<span class="followups-label">Ask next</span>' in html
    for q in EXAMPLE_QUESTIONS:
        assert f'<button type="button" class="chip" data-fill="{q}">{q}</button>' in html
    assert not any(q in vague["narrative"] for q in EXAMPLE_QUESTIONS)  # said once


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_d59_amended_the_page_never_searches_the_narrative_for_a_notice():
    """D54 as amended: the server puts every notice in the narrative by construction (loop.py), so
    the page prints none on its own; it used to print one only if the narrative's text lacked it."""
    a = {"conversation_id": "c", "narrative": "Text.", "narrative_source": "template", "narrative_reason": "provider_failed",
         "narrative_basis": "nothing", "results": [], "notices": ["A newer snapshot exists."], "changed": [],
         "follow_ups": [], "guard": {"replaced": False}}
    html = render(a)
    assert "A newer snapshot exists." not in html and 'class="note notice"' not in html
