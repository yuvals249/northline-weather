"""Regression test for pilot failure (c), "a flood figure nobody could trace" (T039, FR-037, D8, D14).

Every flood figure lists the Storm Events record IDs it was counted from, on the fixture and on
the committed real snapshot, and an answer stating a flood number that no tool returned fails
the number guard and is replaced by the template.
"""

from pathlib import Path

import pytest

from northline.assistant.providers.scripted import ScriptedTurn
from northline.config import load_config
from northline.engine.measures import _loaded_years, figure
from northline.engine.seasons import periods_for
from northline.snapshot import current_snapshot, open_snapshot

ROOT = Path(__file__).resolve().parents[2]
T1 = {"Authorization": "Bearer token-one"}


def _sql_flood_records(cfg, snapshot, hub_id, window="history", year=None):
    """Flood record IDs and flood days straight from the events table, over the loaded years."""
    measure = cfg.measure("floods")
    loaded = _loaded_years(snapshot)
    ids, days = [], 0
    for s in periods_for(cfg, measure, window, year):
        if not all(y in loaded for y in s.years):
            continue
        marks = ",".join("?" for _ in measure.event_types)
        rows = snapshot.conn.execute(
            f"SELECT event_id, begin_date FROM events WHERE hub_id = ? AND event_type IN ({marks})"
            " AND begin_date BETWEEN ? AND ?",
            (hub_id, *measure.event_types, s.start.isoformat(), s.end.isoformat()),
        ).fetchall()
        ids += [r[0] for r in rows]
        days += len({r[1] for r in rows})
    return sorted(ids), days


def test_every_fixture_flood_figure_lists_its_records(config, snapshot):
    for hub in config.hubs:
        f = figure(config, snapshot, hub.id, "floods")
        ids, days = _sql_flood_records(config, snapshot, hub.id)
        assert f.source.record_ids == ids, hub.id
        assert f.source.dataset == "NOAA Storm Events" and f.source.event_types == list(config.measure("floods").event_types)
        assert f.value == pytest.approx(days / f.coverage.seasons_used), hub.id


@pytest.fixture(scope="module")
def real():
    snapshots = ROOT / "data" / "snapshots"
    return load_config(ROOT / "config"), open_snapshot(snapshots / current_snapshot(snapshots))


@pytest.mark.parametrize("window,year", [("history", None), ("calendar_year", 2024)])
def test_every_real_flood_figure_lists_its_records(real, window, year):
    cfg, snap = real
    for hub in cfg.hubs:
        f = figure(cfg, snap, hub.id, "floods", window, year)
        ids, days = _sql_flood_records(cfg, snap, hub.id, window, year)
        assert f.source.record_ids == ids and len(ids) >= days, hub.id
        assert f.value == pytest.approx(days / f.coverage.seasons_used), hub.id


def test_an_untraceable_flood_number_fails_the_guard(make_ask_client):
    turn = ScriptedTurn(tool_calls=[("get_hub_figures", {"hub_id": "golf", "measures": ["floods"]})])
    planted = "Golf averages 1.4 flood days per year over 2021 to 2025."
    client, _, _ = make_ask_client([turn, ScriptedTurn(text=planted)])
    a = client.post("/v1/ask", json={"question": "How often does Golf flood?"}, headers=T1).json()
    assert a["narrative_source"] == "template" and a["guard"]["failed_numbers"] == ["1.4"]
    (fig,) = a["results"][0]["data"]["figures"]
    assert fig["value"] == 0.75 and fig["source"]["record_ids"] == [2601, 2602, 2603, 2604]
    assert "from 4 Storm Events records (IDs in the result)" in a["narrative"]

    good = "Golf averages 0.75 flood days per year (4 records) over 2021 to 2025."
    client2, _, _ = make_ask_client([turn, ScriptedTurn(text=good)])
    b = client2.post("/v1/ask", json={"question": "How often does Golf flood?"}, headers=T1).json()
    assert b["narrative_source"] == "model" and b["guard"]["passed"], b["guard"]
