"""Demo UI (T031): the page is served, and its renderer shows what the results say.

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
    # D52: every request goes through the session in app.js, to /v1/ask or a CSV URL from csvUrl
    assert "fetch(" not in html
    assert re.findall(r'send\("(/[^"]*)"', js.text) == ["/v1/ask"]
    assert "send(url" in js.text and "/v1/rankings/" in js.text
    assert "\u2013" not in html + js.text and "\u2014" not in html + js.text


def test_page_has_a_sign_in_bar_shown_on_load_and_no_prompt(api_client):
    """D52: the token is entered in a sign-in bar, never window.prompt; the bar is drawn on load."""
    html = api_client.get("/").text
    js = api_client.get("/app.js").text
    assert "prompt(" not in html + js
    for element in ('id="signin"', 'id="token" type="password"', 'id="signin-button"', 'id="change-token"', 'id="signin-message"'):
        assert element in html
    assert html.index('id="signin"') < html.index('id="ask"')  # above the question box
    assert html.rstrip().endswith("</html>") and "showSignIn();  // on load" in html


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
    assert alpha_loc["note"] and alpha_loc["note"] in html
    # D18: the not-ranked hub is listed below the table with its reason and its figures
    echo, hotel = data["not_ranked"]
    section = html.split('<div class="not-ranked">', 1)[1]
    assert f'data-hub="{echo["hub_id"]}"' in section and echo["reason"] in section
    assert '<span class="status">insufficient data</span>' in section
    assert 'data-hub="echo"' not in html.split('<div class="not-ranked">', 1)[0]  # not given a rank
    # D19: alpha's ice is shown as "not applicable", never as 0
    alpha_row = re.search(r'<tr data-hub="alpha">(.*?)</tr>', html).group(1)
    assert '<span class="status">not applicable</span>' in alpha_row
    ice = next(f for f in next(r for r in data["rows"] if r["hub_id"] == "alpha")["figures"] if f["measure_id"] == "ice_storms")
    assert ice["value"] is None and ice["status"] == "not_applicable"
    # parameters used, sources, data as of, CSV download for the same query
    assert "Parameters used" in html and "Sources" in html and f"Data as of {data['data_as_of']}" in html
    assert 'data-csv="/v1/rankings/winter.csv"' in html
    # D22: column headers are readable names, with the full config label on hover
    labels = {m["id"]: m["label"] for m in data["parameters_used"]["measures"]}
    headers = re.findall(r'<th title="([^"]*)">([^<]*)</th>', html)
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
    assert "built from the results by fixed rules" in html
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
    ice = re.search(r'<tr data-measure="ice_storms">(.*?)</tr>', html).group(1)
    assert ice.count('<span class="status">not applicable</span>') == 2 and "<td>0.0000</td>" in ice
    # D18: echo is not ranked: its reason, no scaled value or contribution
    echo = re.search(r'<li data-hub="echo">(.*?)</li>', html).group(1)
    assert "not ranked - insufficient snowfall data" in echo and "rank " not in echo.split("not ranked")[0]
    snow = re.search(r'<tr data-measure="snow_days">(.*?)</tr>', html).group(1)
    assert '<span class="status">insufficient data</span>' in snow and snow.count("<td>-</td>") == 3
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
    snow = re.search(r'<tr data-measure="snow_days">(.*?)</tr>', html).group(1)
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
    hurr = re.search(r'<tr data-measure="hurricanes">(.*?)</tr>', html).group(1)
    golf = re.search(r'<td data-hub="golf">(.*?)</td>', hurr).group(1)
    assert "0.60" in golf and "HURDAT2 covers 5 of 5 years" in golf
    assert "Hits: ALPHA (2022-09-28, AL012022), BRAVO (2024-10-09, AL022024), CHARLIE (2024-10-11, AL032024)" in golf
    alpha = re.search(r'<td data-hub="alpha">(.*?)</td>', hurr).group(1)
    assert '<span class="status">not applicable</span>' in alpha and "0.00" not in alpha
    flood = re.search(r'<tr data-measure="floods">(.*?)</tr>', html).group(1)
    assert "<summary>3 Storm Events records</summary>2901, 2902, 2903</details>" in flood
    assert flood.endswith("<td>Golf</td>")  # highest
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
        assert f'<tr data-hub="{c["hub_id"]}" class="moved">' in html
        before = "not ranked" if c["before"] is None else c["before"]
        assert f'<span class="was">(was {before})</span>' in html
    third = client.post("/v1/ask", json={"question": "winter, without heat", "conversation_id": first["conversation_id"]}, headers=T1).json()
    html = render(third)
    assert '<p class="note notice">Heat is not part of the winter ranking, so excluding it changes nothing.</p>' in html
    assert "Not part of this ranking, so excluding them changes nothing: heat" in html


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
    if (step.op === "needsSignIn") result = session.needsSignIn();
    if (step.op === "signIn") result = session.signIn(step.token);
    if (step.op === "ask") {
      result = await session.ask(step.question, null);
      if (result.body) result = { kind: result.kind, conversation_id: result.body.conversation_id, html: ui.renderAnswer(result.body) };
    }
    if (step.op === "csv") {
      result = await session.csv(step.url);
      if (result.blob) result = { kind: result.kind, name: result.name, text: await result.blob.text() };
    }
    out.push({ op: step.op, result: result, stored: storage.getItem("northline-token"), sent: sent.length });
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


def recorded(resp) -> dict:
    """A real server response, as the fake fetch replays it."""
    keep = ("content-type", "content-disposition")
    return {"status": resp.status_code, "headers": {k: v for k, v in resp.headers.items() if k in keep}, "body": resp.text}


QUESTION = "Which hubs are worst in winter?"
WRONG = {"Authorization": "Bearer wrong-token"}


@pytest.fixture
def ask_client(make_ask_client):
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, _ = make_ask_client(turns)
    return client


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_ask_with_a_wrong_token_then_the_right_one(ask_client):
    """On load no token is set; a 401 clears the wrong token with the fixed message; the right
    token then works. The 401 and the answer are the real server's responses."""
    unauthorized = ask_client.post("/v1/ask", json={"question": QUESTION}, headers=WRONG)
    answer = ask_client.post("/v1/ask", json={"question": QUESTION}, headers=T1)
    assert unauthorized.status_code == 401 and answer.status_code == 200
    run = run_session(
        [
            {"op": "needsSignIn"},
            {"op": "ask", "question": QUESTION},
            {"op": "signIn", "token": "wrong-token"},
            {"op": "ask", "question": QUESTION},
            {"op": "needsSignIn"},
            {"op": "signIn", "token": "  token-one  "},
            {"op": "ask", "question": QUESTION},
        ],
        [recorded(unauthorized), recorded(answer)],
    )
    on_load, before, wrong_in, wrong, after, right_in, right = run["steps"]
    msgs = run["messages"]
    assert on_load["result"] is True  # the page opens the sign-in bar on load
    assert before["result"] == {"kind": "signin", "message": msgs["signin"]} and before["sent"] == 0
    assert wrong_in["result"] is None and wrong_in["stored"] == "wrong-token"
    assert wrong["result"] == {"kind": "unauthorized", "status": 401, "message": "Invalid sign-in token. Please enter it again."}
    assert wrong["stored"] is None and after["result"] is True
    assert right_in["stored"] == "token-one"
    assert right["result"]["kind"] == "ok" and right["result"]["conversation_id"] == answer.json()["conversation_id"]
    assert "Alpha ranks first." in right["result"]["html"]
    assert [s["authorization"] for s in run["sent"]] == ["Bearer wrong-token", "Bearer token-one"]
    assert all(s["url"] == "/v1/ask" and s["method"] == "POST" for s in run["sent"])
    assert msgs["network"] not in json.dumps(run["steps"]) and run["left"] == 0


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_csv_with_a_wrong_token_then_the_right_one(api_client):
    url = "/v1/rankings/winter.csv?region=midwest"
    unauthorized = api_client.get(url, headers=WRONG)
    csv_resp = api_client.get(url, headers=T1)
    assert unauthorized.status_code == 401 and csv_resp.status_code == 200
    run = run_session(
        [
            {"op": "signIn", "token": "wrong-token"},
            {"op": "csv", "url": url},
            {"op": "signIn", "token": "token-one"},
            {"op": "csv", "url": url},
        ],
        [recorded(unauthorized), recorded(csv_resp)],
    )
    _, wrong, _, right = run["steps"]
    assert wrong["result"]["kind"] == "unauthorized" and wrong["result"]["message"] == run["messages"]["invalidToken"]
    assert wrong["stored"] is None
    assert right["result"]["kind"] == "ok" and right["result"]["text"] == csv_resp.text
    assert right["result"]["name"].endswith(".csv")
    assert [s["authorization"] for s in run["sent"]] == ["Bearer wrong-token", "Bearer token-one"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_token_that_is_not_visible_ascii_is_never_sent():
    """A Hebrew-layout token made fetch throw before sending (shown as a network error) and an
    accented one got a 500; both stayed stored. Now neither is stored or sent."""
    steps = [{"op": "signIn", "token": t} for t in ("\u05d8\u05d5\u05e7\u05df", "caf\u00e9", "demo\u2011token", "has space", "")]
    steps += [{"op": "ask", "question": QUESTION}, {"op": "csv", "url": "/v1/rankings/winter.csv"}]
    run = run_session(steps, [])
    msgs = run["messages"]
    assert [s["result"] for s in run["steps"][:4]] == [msgs["badCharacters"]] * 4
    assert run["steps"][4]["result"] == msgs["signin"]
    assert all(s["stored"] is None for s in run["steps"])
    assert run["steps"][5]["result"]["kind"] == "signin" and run["steps"][6]["result"]["kind"] == "signin"
    assert run["sent"] == []
    # a bad token already stored (for example by the previous page) is dropped, not sent
    stale = run_session([{"op": "ask", "question": QUESTION}], [], seed={"northline-token": "caf\u00e9"})
    assert stale["steps"][0]["result"]["kind"] == "signin" and stale["steps"][0]["stored"] is None
    assert stale["sent"] == []


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_each_failure_gets_its_own_message_and_keeps_the_token(ask_client):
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
        [recorded(empty), plain_500, {"reject": True}, not_json, plain_500, {"reject": True}],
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
    assert all(s["stored"] == "token-one" for s in run["steps"])  # only a 401 clears the token

