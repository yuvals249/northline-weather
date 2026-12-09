"""The change report between two snapshots (T047, US7, FR-021, D39).

A second fixture snapshot is the first one with two known edits:
- Alpha: 2022-11-15 snowfall 0.5 in becomes 2.0 in, so winter 2022-23 has 13 days with 1.0 in
  or more instead of 12: snow days mean(10, 12, 10, 8) = 10.0 becomes mean(10, 13, 10, 8) =
  10.25 (the measurable count does not change: 0.5 in was already measurable);
- Charlie: snowfall blank in winters 2022-23 and 2023-24, so only 3 of 5 winters pass the
  completeness rule (4 needed): snow days 8.0 to insufficient data, and Charlie leaves the
  winter and all-hazards rankings (D18). Alpha stays the snow maximum, so every hub below
  Charlie moves up one place and no other figure changes.
"""

import json
import shutil
import sqlite3

import pytest

from northline.assistant.providers.scripted import ScriptedTurn
from northline.engine.changes import NO_EARLIER, NoEarlierSnapshot, changes
from tests.fixtures.build_fixture import DATA_AS_OF, EXPECTED, SNAPSHOT_ID, STATIONS

NEW_ID, NEW_AS_OF = "20261207T000000Z", "2026-12-07"
T1 = {"Authorization": "Bearer token-one"}


@pytest.fixture(scope="module")
def two_snapshots(snapshots_root, tmp_path_factory):
    root = tmp_path_factory.mktemp("two")
    shutil.copytree(snapshots_root / SNAPSHOT_ID, root / SNAPSHOT_ID)
    shutil.copytree(snapshots_root / SNAPSHOT_ID, root / NEW_ID)
    db = sqlite3.connect(root / NEW_ID / "weather.sqlite")
    with db:
        n = db.execute(
            "UPDATE daily_obs SET value = 2.0, raw_value = 51 WHERE station_id = ? AND element = 'SNOW' AND date = '2022-11-15' AND value = 0.5",
            (STATIONS["alpha"],),
        ).rowcount
        assert n == 1
        db.execute(
            "UPDATE daily_obs SET value = NULL, raw_value = NULL WHERE station_id = ? AND element = 'SNOW' "
            "AND date BETWEEN '2022-11-01' AND '2024-03-31' AND CAST(substr(date, 6, 2) AS INTEGER) IN (11, 12, 1, 2, 3)",
            (STATIONS["charlie"],),
        )
    db.close()
    manifest = json.loads((root / NEW_ID / "manifest.json").read_text())
    manifest.update(snapshot_id=NEW_ID, data_as_of=NEW_AS_OF)
    (root / NEW_ID / "manifest.json").write_text(json.dumps(manifest))
    return root


def _by_hub(report):
    return {h.hub_id: h for h in report.hubs}


def test_the_report_lists_exactly_the_changed_figures(config, two_snapshots):
    r = changes(config, two_snapshots, NEW_ID)
    assert (r.from_snapshot.snapshot_id, r.from_snapshot.data_as_of) == (SNAPSHOT_ID, DATA_AS_OF)
    assert (r.to_snapshot.snapshot_id, r.to_snapshot.data_as_of) == (NEW_ID, NEW_AS_OF)
    hubs = _by_hub(r)
    alpha = hubs["alpha"]
    assert [(f.measure_id, f.old.value, f.new.value) for f in alpha.figures] == [("snow_days", EXPECTED["snow_days_avg"]["alpha"], 10.25)]
    assert alpha.ranks == []  # still first in both rankings
    charlie = hubs["charlie"]
    snow = {f.measure_id: f for f in charlie.figures}
    assert set(snow) == {"snow_days", "snow_days_measurable"}
    assert (snow["snow_days"].old.value, snow["snow_days"].old.status) == (EXPECTED["snow_days_avg"]["charlie"], "ok")
    assert (snow["snow_days"].new.value, snow["snow_days"].new.status) == (None, "insufficient_data")
    assert snow["snow_days_measurable"].new.status == "insufficient_data"
    assert "1996" not in snow["snow_days"].window and "winter" in snow["snow_days"].window.lower()
    # every other hub: no figure changed
    assert all(h.figures == [] for hid, h in hubs.items() if hid not in ("alpha", "charlie"))


def test_rank_changes_follow_charlie_leaving_the_rankings(config, two_snapshots):
    hubs = _by_hub(changes(config, two_snapshots, NEW_ID))
    winter = {hid: (x.old_rank, x.new_rank) for hid, h in hubs.items() for x in h.ranks if x.ranking == "winter"}
    old = {h: i + 1 for i, h in enumerate(EXPECTED["winter_order"])}
    assert winter == {"charlie": (old["charlie"], None), "bravo": (3, 2), "foxtrot": (4, 3), "delta": (5, 4), "golf": (6, 5)}
    assert old["bravo"] == 3 and old["golf"] == 6
    allh = {hid: (x.old_rank, x.new_rank) for hid, h in hubs.items() for x in h.ranks if x.ranking == "all"}
    old = {h: i + 1 for i, h in enumerate(EXPECTED["all_order"])}
    assert allh == {"charlie": (old["charlie"], None), "bravo": (5, 4), "delta": (6, 5)}


def test_unchanged_hubs_and_the_hub_filter(config, two_snapshots):
    r = changes(config, two_snapshots, NEW_ID)
    assert r.unchanged_hubs == ["echo", "hotel"]  # not ranked before and after, figures the same
    one = changes(config, two_snapshots, NEW_ID, hub_id="echo")
    assert one.hubs == [] and one.unchanged_hubs == ["echo"] and one.query.hub_id == "echo"
    denver_like = changes(config, two_snapshots, NEW_ID, hub_id="delta")
    assert [h.hub_id for h in denver_like.hubs] == ["delta"] and denver_like.hubs[0].figures == []


def test_a_single_snapshot_has_nothing_to_compare(config, snapshots_root):
    with pytest.raises(NoEarlierSnapshot) as exc:
        changes(config, snapshots_root, SNAPSHOT_ID)
    assert exc.value.args[0] == NO_EARLIER.format(snapshot_id=SNAPSHOT_ID, data_as_of=DATA_AS_OF)
    assert "no earlier snapshot" in exc.value.args[0]


# ---------------------------------------------------------------- API and tool


def _client(root, monkeypatch, tmp_path, turns=()):
    from fastapi.testclient import TestClient

    from northline.api.app import create_app
    from northline.assistant.providers.scripted import ScriptedProvider
    from tests.fixtures.build_fixture import CONFIG_DIR

    monkeypatch.setenv("NORTHLINE_TOKENS", "analyst1:token-one")
    app = create_app(config_dir=CONFIG_DIR, snapshots_root=root, provider=ScriptedProvider(list(turns)), audit_dir=tmp_path / "a")
    return TestClient(app)


def test_api_changes(config, two_snapshots, monkeypatch, tmp_path):
    with _client(two_snapshots, monkeypatch, tmp_path) as client:
        body = client.get("/v1/changes", headers=T1).json()
        assert body == changes(config, two_snapshots, NEW_ID).model_dump(mode="json")
        one = client.get("/v1/changes", params={"hub": "charlie", "from": SNAPSHOT_ID, "to": NEW_ID}, headers=T1).json()
        assert [h["hub_id"] for h in one["hubs"]] == ["charlie"]
        bad = client.get("/v1/changes", params={"hub": "nowhere"}, headers=T1)
        assert bad.status_code == 404 and "alpha" in bad.json()["valid"]
        bad = client.get("/v1/changes", params={"from": "19990101T000000Z"}, headers=T1)
        assert bad.status_code == 404 and bad.json()["valid"] == [SNAPSHOT_ID, NEW_ID]
        assert client.get("/v1/changes", headers=T1).content == client.get("/v1/changes", headers=T1).content


def test_api_single_snapshot_gives_404_with_the_message(snapshots_root, monkeypatch, tmp_path):
    with _client(snapshots_root, monkeypatch, tmp_path) as client:
        resp = client.get("/v1/changes", headers=T1)
        assert resp.status_code == 404
        assert resp.json() == {"error": NO_EARLIER.format(snapshot_id=SNAPSHOT_ID, data_as_of=DATA_AS_OF)}


def test_ask_what_changed_for_a_hub(config, two_snapshots, monkeypatch, tmp_path):
    """US7 scenario 1 through the assistant, with a template narrative."""
    turns = [ScriptedTurn(tool_calls=[("get_changes", {"hub_id": "charlie"})]), ScriptedTurn(text=None)]
    with _client(two_snapshots, monkeypatch, tmp_path, turns) as client:
        a = client.post("/v1/ask", json={"question": "What changed for Charlie since the last refresh?"}, headers=T1).json()
    assert a["results"] == [{"kind": "changes", "data": changes(config, two_snapshots, NEW_ID, hub_id="charlie").model_dump(mode="json")}]
    assert a["query"] == {"tool": "get_changes", "hub_id": "charlie"}
    text = a["narrative"]
    assert f"{SNAPSHOT_ID} (data as of {DATA_AS_OF})" in text and f"{NEW_ID} (data as of {NEW_AS_OF})" in text
    assert "8.00 to insufficient data" in text and "winter rank: 2 to not ranked" in text


def test_ask_with_a_single_snapshot_says_there_is_nothing_to_compare(snapshots_root, monkeypatch, tmp_path):
    """US7 scenario 2: the message, not the generic no-result text."""
    turns = [ScriptedTurn(tool_calls=[("get_changes", {"hub_id": "delta"})]), ScriptedTurn(text=None)]
    with _client(snapshots_root, monkeypatch, tmp_path, turns) as client:
        a = client.post("/v1/ask", json={"question": "What changed for Delta since the last refresh?"}, headers=T1).json()
    assert a["results"] == [] and a["narrative"] == NO_EARLIER.format(snapshot_id=SNAPSHOT_ID, data_as_of=DATA_AS_OF)


def test_the_ui_renders_the_change_table(config, two_snapshots, monkeypatch, tmp_path):
    from tests.contract.test_ui import NODE, render

    if NODE is None:
        pytest.skip("node is not installed")
    turns = [ScriptedTurn(tool_calls=[("get_changes", {})]), ScriptedTurn(text=None)]
    with _client(two_snapshots, monkeypatch, tmp_path, turns) as client:
        a = client.post("/v1/ask", json={"question": "What changed since the last refresh?"}, headers=T1).json()
    html = render(a)
    table = html.split('<section class="changes">', 1)[1]
    assert f"{SNAPSHOT_ID} (data as of {DATA_AS_OF}) to {NEW_ID} (data as of {NEW_AS_OF})" in table
    assert "<td>10.00</td><td>10.25</td>" in table and "<td>8.00</td><td>insufficient data</td>" in table
    assert "<td>Winter rank</td><td>2</td><td>not ranked</td>" in table
