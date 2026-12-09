"""D65: a known change in how the source reported a hub's records of one measure (config
`reporting_changes`: hub, measure, start year, one sentence, source) is shown with every figure of
that hub and measure whose window reaches the start year: as a notice on every answer (the
model's, the template's and a refusal's evidence), on every card (ranking, comparison, lookup,
explanation), in every API result and in the CSV. It changes no count and no score, and it is
part of config.version, like damage.notes, so two answers with the same version never differ by
a note. Found by the design.md check: Miami's flood days jump about 8x from
2015 while heavy-rain days stay level, so "Miami vs Houston for hurricanes and flooding" compared
biased figures without saying so."""

import csv
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from northline.assistant.providers.scripted import ScriptedTurn
from northline.assistant.tools import dispatch
from northline.config import load_config
from northline.engine.measures import figure
from northline.engine.ranking import rank
from tests.fixtures.build_fixture import CONFIG_DIR, SNAPSHOT_ID

T1 = {"Authorization": "Bearer token-one"}
NOTE = "Bravo's flood records changed from 2023: test note."
NOTICE = f"Reporting change: {NOTE}"
ENTRY = f'''
[[reporting_changes]]
hub = "bravo"
measure = "floods"
start_year = 2023
note = "{NOTE}"
source = "A check of the fixture data"
'''
APP_JS = Path(__file__).resolve().parents[2] / "src" / "northline" / "web" / "app.js"


@pytest.fixture
def rc_dir(tmp_path) -> Path:
    d = tmp_path / "config_rc"
    shutil.copytree(CONFIG_DIR, d)
    (d / "settings.toml").write_text((d / "settings.toml").read_text() + ENTRY)
    return d


@pytest.fixture
def rc_config(rc_dir):
    return load_config(rc_dir)


def _ask(client, question):
    resp = client.post("/v1/ask", json={"question": question}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_d65_the_figure_carries_the_change_only_where_its_window_reaches_the_start_year(rc_config, config, snapshot):
    fig = figure(rc_config, snapshot, "bravo", "floods")
    assert fig.reporting_change is not None and fig.reporting_change.note == NOTE and fig.reporting_change.start_year == 2023
    assert figure(rc_config, snapshot, "bravo", "floods", "calendar_year", 2022).reporting_change is None  # before the change
    assert figure(rc_config, snapshot, "bravo", "floods", "calendar_year", 2024).reporting_change is not None
    assert figure(rc_config, snapshot, "alpha", "floods").reporting_change is None  # another hub
    assert figure(rc_config, snapshot, "bravo", "severe_storms").reporting_change is None  # another measure


def test_d65_no_count_or_score_changes_but_the_version_does(rc_config, config, snapshot):
    assert rc_config.version != config.version  # what an answer shows changed
    with_rc = rank(rc_config, snapshot, "all").model_dump(mode="json")
    plain = rank(config, snapshot, "all").model_dump(mode="json")
    assert [(r["hub_id"], r["score"]) for r in with_rc["rows"]] == [(r["hub_id"], r["score"]) for r in plain["rows"]]
    a, b = figure(rc_config, snapshot, "bravo", "floods"), figure(config, snapshot, "bravo", "floods")
    assert a.model_dump(exclude={"reporting_change", "config_version"}) == b.model_dump(exclude={"reporting_change", "config_version"})


@pytest.mark.parametrize(
    "entry, error",
    [
        ('hub = "nowhere"\nmeasure = "floods"', "unknown hub"),
        ('hub = "bravo"\nmeasure = "rain_days"', "unknown measure"),
    ],
)
def test_d65_a_bad_entry_fails_at_load(tmp_path, entry, error):
    d = tmp_path / "bad"
    shutil.copytree(CONFIG_DIR, d)
    (d / "settings.toml").write_text(
        (d / "settings.toml").read_text() + f'\n[[reporting_changes]]\n{entry}\nstart_year = 2023\nnote = "x"\nsource = "y"\n'
    )
    with pytest.raises(ValueError, match=error):
        load_config(d)


@pytest.mark.parametrize(
    "tool, args",
    [
        ("rank_hubs", {"group": "all"}),
        ("rank_hubs", {"group": "flood"}),
        ("compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["flood"]}),
        ("get_hub_figures", {"hub_id": "bravo", "measures": ["floods"]}),
        ("explain_ranking", {"hub_id": "bravo", "group": "all"}),
    ],
)
def test_d65_every_tool_that_shows_the_figure_gives_the_notice(rc_config, snapshot, tool, args):
    res = dispatch(rc_config, snapshot, tool, args)
    assert res.ok and res.notes == [NOTICE], res.notes
    assert res.output["notes_shown_to_user"] == [NOTICE]


def test_d65_tools_that_do_not_show_it_give_no_notice(rc_config, snapshot):
    assert dispatch(rc_config, snapshot, "rank_hubs", {"group": "winter"}).notes == []
    assert dispatch(rc_config, snapshot, "compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["snow"]}).notes == []
    assert dispatch(rc_config, snapshot, "get_hub_figures", {"hub_id": "alpha", "measures": ["floods"]}).notes == []


COMPARE = ScriptedTurn(tool_calls=[("compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["flood"]})])


@pytest.mark.parametrize(
    "turns, reason",
    [
        ([COMPARE, ScriptedTurn(text="Here is the comparison.")], "model"),
        ([COMPARE, ScriptedTurn(text="Bravo had 999 flood days.")], "guard_replaced"),
        ([ScriptedTurn(tool_calls=[("decline", {"reason": "forecast", "offer_evidence": ["alpha", "bravo"], "hazards": ["flood"]})])], "refused"),
    ],
)
def test_d65_every_answer_path_says_it_once_in_the_narrative(make_ask_client, rc_dir, turns, reason):
    client, _, _ = make_ask_client(turns, config_dir=rc_dir)
    a = _ask(client, "Alpha vs Bravo for flooding")
    assert a["narrative_reason"] == reason and a["results"][0]["kind"] == "comparison"
    assert a["notices"] == [NOTICE] and a["narrative"].count(NOTICE) == 1


def test_d65_the_structured_api_and_the_csv_carry_it(rc_dir, snapshots_root, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from northline.api.app import create_app

    monkeypatch.setenv("NORTHLINE_TOKENS", "analyst1:token-one")
    with TestClient(create_app(config_dir=rc_dir, snapshots_root=snapshots_root, audit_dir=tmp_path)) as client:
        body = client.get("/v1/compare", params=[("hubs", "alpha"), ("hubs", "bravo"), ("hazards", "flood")], headers=T1).json()
        rcs = [f.get("reporting_change") for m in body["measures"] for f in m["figures"]]
        assert rcs.count(None) == 1 and [r for r in rcs if r] == [{"start_year": 2023, "note": NOTE, "source": "A check of the fixture data"}]
        text = client.get("/v1/rankings/all.csv", headers=T1).text
    rows = list(csv.DictReader(io.StringIO(text)))
    marked = [(r["hub_id"], r["measure_id"]) for r in rows if r["reporting_change"]]
    assert marked == [("bravo", "floods")]
    row = next(r for r in rows if (r["hub_id"], r["measure_id"]) == ("bravo", "floods"))
    assert (row["reporting_change_since"], row["reporting_change"]) == ("2023", NOTE)


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="needs Node for the page's render functions")
@pytest.mark.parametrize(
    "call, kind",
    [
        (("rank_hubs", {"group": "all"}), "ranking"),
        (("compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["flood"]}), "comparison"),
        (("get_hub_figures", {"hub_id": "bravo", "measures": ["floods"]}), "figures"),
        (("explain_ranking", {"hub_id": "bravo", "group": "all"}), "explanation"),
    ],
)
def test_d65_every_card_shows_it_once(make_ask_client, rc_dir, call, kind):
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[call]), ScriptedTurn(text="Here it is.")], config_dir=rc_dir)
    a = _ask(client, "A question")
    assert a["results"][0]["kind"] == kind
    fn = {"ranking": "renderRanking", "comparison": "renderComparison", "figures": "renderFigures", "explanation": "renderExplanation"}[kind]
    script = f"const ui = require({json.dumps(str(APP_JS))}); process.stdout.write(ui.{fn}({json.dumps(a['results'][0]['data'])}));"
    html = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True, timeout=30).stdout
    assert html.count('class="note reporting-change"') == 1 and "Reporting change: " + NOTE.replace("'", "&#39;") in html.replace("&#039;", "&#39;").replace("'", "&#39;")
