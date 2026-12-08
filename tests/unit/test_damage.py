"""Reported damage (T041, FR-011, FR-011a, D11 to D13, D15, D16, D28).

Expected values come from the EVENTS design in tests/fixtures/build_fixture.py, not from the
engine. Numbers in comments refer to the fixture's event IDs.
"""

import shutil
import sqlite3
from pathlib import Path

import pytest

from northline.config import load_config
from northline.engine import damage as damage_mod
from northline.engine.compare import compare
from northline.engine.damage import damage
from northline.engine.explain import explain
from northline.engine.measures import UnknownHub, UnknownMeasure, figure
from northline.engine.ranking import groups, rank
from northline.engine.seasons import WindowError
from northline.snapshot import open_snapshot
from tests.fixtures.build_fixture import CONFIG_DIR, EVENTS, SNAPSHOT_ID

H = {"Authorization": "Bearer token-one"}
SRC = Path(__file__).resolve().parents[2] / "src" / "northline"


def block(cfg, snap, hub, measure, window="history", year=None):
    (r,) = damage(cfg, snap, [hub], [measure], window, year).reports
    return r


def _snapshot_with_damage(snapshots_root, tmp_path, name, sql):
    """A copy of the fixture snapshot with the damage columns changed."""
    dest = tmp_path / name
    shutil.copytree(snapshots_root / SNAPSHOT_ID, dest / SNAPSHOT_ID)
    conn = sqlite3.connect(dest / SNAPSHOT_ID / "weather.sqlite")
    conn.execute(sql)
    conn.commit()
    conn.close()
    return open_snapshot(dest / SNAPSHOT_ID)


# (1) never in a score ------------------------------------------------------------------------


def _scored_outputs(cfg, snap):
    out = []
    for g in groups(cfg):
        r = rank(cfg, snap, g)
        out.append(r.model_dump(exclude={"snapshot_id"}))
    out.append(explain(cfg, snap, "alpha", "bravo").model_dump())
    out.append(explain(cfg, snap, "foxtrot", group="all").model_dump())
    out.append(compare(cfg, snap, ["golf", "hotel"]).model_dump())
    return out


def test_1_damage_never_changes_a_score(config, snapshot, snapshots_root, tmp_path):
    base = _scored_outputs(config, snapshot)
    blank = _snapshot_with_damage(
        snapshots_root, tmp_path, "blank", "UPDATE events SET damage_property_usd = NULL, damage_crops_usd = NULL"
    )
    other = _snapshot_with_damage(
        snapshots_root, tmp_path, "other",
        "UPDATE events SET damage_property_usd = event_id * 1000000.0, damage_crops_usd = 7.0",
    )
    assert _scored_outputs(config, blank) == base and _scored_outputs(config, other) == base
    # but the damage report does change, so the copies really differ
    assert block(config, other, "golf", "floods").property.reported_total_usd != block(config, snapshot, "golf", "floods").property.reported_total_usd


def test_1_no_damage_field_in_scored_results(config, snapshot, api_client):
    for text in (
        rank(config, snapshot, "all").model_dump_json(),
        explain(config, snapshot, "alpha", "bravo").model_dump_json(),
        compare(config, snapshot, ["golf", "hotel"]).model_dump_json(),
        figure(config, snapshot, "golf", "floods").model_dump_json(),
        api_client.get("/v1/rankings/all.csv", headers=H).text,
    ):
        assert "damage" not in text.lower() and "_usd" not in text.lower()


def test_1_only_damage_py_reads_the_damage_columns():
    readers = [p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if "damage_property" in p.read_text()]
    assert sorted(readers) == ["engine/damage.py", "refresh/build.py", "refresh/storm_events.py", "snapshot.py"]


# (2) always labelled, (3) blank never zero, (4) event IDs --------------------------------------


def test_2_every_report_carries_the_label(config, snapshot):
    d = damage(config, snapshot, [h.id for h in config.hubs])
    assert d.label == config.settings.damage.label
    assert len(d.reports) == len(config.hubs) * len(config.settings.damage.measures)
    assert all(r.label == config.settings.damage.label for r in d.reports)
    assert "Community-wide, not Northline's costs, not adjusted for inflation." in d.label


def test_3_blank_is_not_reported_and_zero_is_zero(config, snapshot):
    ice = block(config, snapshot, "alpha", "ice_storms")
    # 1001 $25,000; 1002 blank; 1003 a reported 0.00K
    assert [(e.event_id, e.property_usd) for e in ice.events] == [(1001, 25000.0), (1002, None), (1003, 0.0)]
    assert (ice.property.reported_total_usd, ice.property.events_reported, ice.property.events_not_reported) == (25000.0, 2, 1)
    # crops: only 1003 reports one, as 0: the total is $0, not "not reported"
    assert (ice.crops.reported_total_usd, ice.crops.events_reported) == (0.0, 1)
    # bravo's ice storm record has no amounts at all: not reported, never $0
    bravo = block(config, snapshot, "bravo", "ice_storms")
    assert bravo.status == "ok" and bravo.property.reported_total_usd is None and bravo.property.events_not_reported == 1


def test_4_every_amount_lists_its_event_ids(config, snapshot):
    d = damage(config, snapshot, [h.id for h in config.hubs])
    for r in d.reports:
        assert r.events_matched == len(r.events) == len({e.event_id for e in r.events})
        designed = {e[0]: (e[7], e[8]) for e in EVENTS}
        for e in r.events:
            assert (e.property_usd, e.crops_usd) == designed[e.event_id]
        total = sum(e.property_usd for e in r.events if e.property_usd is not None)
        assert (r.property.reported_total_usd or 0.0) == pytest.approx(total)


# (5) no double counting -----------------------------------------------------------------------


def test_5_no_event_in_two_blocks(config, snapshot):
    d = damage(config, snapshot, [h.id for h in config.hubs])
    for hub in config.hubs:
        ids = [e.event_id for r in d.reports if r.hub_id == hub.id for e in r.events]
        assert len(ids) == len(set(ids)), hub.id
    golf = {r.measure_id: [e.event_id for e in r.events] for r in d.reports if r.hub_id == "golf"}
    assert 2603 in golf["floods"] and 2603 not in golf["hurricanes"]  # Storm Surge/Tide only under floods
    assert set(golf["hurricanes"]) == {2701, 2702, 2704}


# (6) hurricanes: only the counted storms, configured window -----------------------------------


def test_6_hurricane_damage_matches_hits(config, snapshot):
    r = block(config, snapshot, "golf", "hurricanes")
    got = {e.event_id: (e.storm_id, e.hit_date, e.flags) for e in r.events}
    assert got == {
        2701: ("AL012022", "2022-09-28", []),  # begins on the hit date
        2702: ("AL012022", "2022-09-28", []),  # 2 days after: inside the window
        2704: ("AL022024", "2024-10-09", ["matched_two_hits"]),  # 1 day after BRAVO, 1 before CHARLIE: earlier storm
    }
    assert r.records_not_included.reasons == {"outside_window": 1} and r.records_not_included.event_ids == [2703]
    assert [(s.name, s.events_matched) for s in r.storms] == [("ALPHA", 2), ("BRAVO", 1), ("CHARLIE", 0)]
    assert r.property.reported_total_usd == 3075000.0  # 3,000,000 + blank + 75,000
    assert "HURDAT2" in r.source["matched_to"] and r.note == config.settings.damage.notes["hurricanes"]


def test_6_the_match_window_is_configuration(config, snapshot, tmp_path):
    cfg_dir = tmp_path / "config_window"
    shutil.copytree(CONFIG_DIR, cfg_dir)
    settings = cfg_dir / "settings.toml"
    text = settings.read_text()
    assert "match_days_after = 2" in text
    settings.write_text(text.replace("match_days_after = 2", "match_days_after = 1"))
    narrow = load_config(cfg_dir)
    r = block(narrow, snapshot, "golf", "hurricanes")
    assert {e.event_id for e in r.events} == {2701, 2704}  # 2702 (2 days after) now falls outside
    assert r.records_not_included.event_ids == [2702, 2703]


def test_6_inland_hub_hurricane_damage_is_not_applicable(config, snapshot):
    r = block(config, snapshot, "foxtrot", "hurricanes")  # foxtrot has a Tropical Storm record (2801)
    assert r.status == "not_applicable" and r.events == [] and r.property.reported_total_usd is None


# (7) flood note, (8) station-day matching, (9) insufficient data -------------------------------


def test_7_flood_note(config, snapshot):
    r = block(config, snapshot, "golf", "floods")
    assert r.note == "Flood totals include flooding and storm surge caused by hurricanes and tropical storms."
    assert [e.event_id for e in r.events] == [2601, 2602, 2603, 2604]


def test_8_snow_cold_heat_match_counted_station_days(config, snapshot):
    snow = block(config, snapshot, "alpha", "snow_days")
    assert [(e.event_id, e.matched_day) for e in snow.events] == [(3001, "2022-12-01")]
    # 3002 (2023-03-15, no snow that day) and 3003 (Feb 2024, in the season below the rule)
    assert snow.records_not_included.reasons == {"no_counted_day": 1, "station_days_unknown": 1}
    assert snow.records_not_included.event_ids == [3002, 3003]
    cold = block(config, snapshot, "bravo", "cold_days")
    assert [(e.event_id, e.matched_day) for e in cold.events] == [(3005, "2024-01-02")]
    assert cold.property.reported_total_usd is None and cold.crops.reported_total_usd == 5000.0
    heat = block(config, snapshot, "foxtrot", "heat_days")
    assert [(e.event_id, e.matched_day) for e in heat.events] == [(3006, "2023-07-05")]
    assert heat.property.reported_total_usd == 0.0 and heat.records_not_included.reasons == {"no_counted_day": 1}
    # Ice Storm records never appear in the snow block
    assert all(e.event_type != "Ice Storm" for e in snow.events)
    assert "USW" not in snow.source["matched_to"] and "FX000000001" in snow.source["matched_to"]


def test_9_insufficient_data_is_never_zero(config, snapshot):
    echo = block(config, snapshot, "echo", "snow_days")  # LA-like: snowfall never reported
    assert echo.status == "insufficient_data" and echo.events == []
    assert echo.property.reported_total_usd is None and echo.records_not_included.reasons == {"station_days_unknown": 1}


# (10) records not included, no matching records ------------------------------------------------


def test_10_not_included_counts_and_no_matching_records(config, snapshot):
    d = damage(config, snapshot, [h.id for h in config.hubs])
    for r in d.reports:
        if r.measure_id in ("ice_storms", "floods", "severe_storms"):
            assert r.records_not_included.count == 0
        assert r.records_not_included.count == sum(r.records_not_included.reasons.values())
        if r.status == "no_matching_records":
            assert r.events == [] and r.property.reported_total_usd is None  # never $0
    delta = block(config, snapshot, "delta", "snow_days")
    assert delta.status == "no_matching_records"


# D13 and D16: station outside its event county -------------------------------------------------


def test_d16_report_names_station_and_event_county(config, snapshot):
    r = block(config, snapshot, "alpha", "snow_days")
    assert r.location.station_county != r.location.event_county and r.location.note
    assert r.location.event_county in r.source["area"]


# windows, errors, endpoint ---------------------------------------------------------------------


def test_windows_and_errors(config, snapshot):
    one = block(config, snapshot, "golf", "hurricanes", "calendar_year", 2024)
    assert [e.event_id for e in one.events] == [2704] and one.period.description.startswith("calendar year 2024")
    assert damage(config, snapshot, ["golf"], ["floods"], "calendar_year").query.year == 2025
    with pytest.raises(UnknownHub):
        damage(config, snapshot, [])
    with pytest.raises(UnknownHub):
        damage(config, snapshot, ["nowhere"])
    with pytest.raises(UnknownMeasure):
        damage(config, snapshot, ["golf"], ["snow_days_measurable"])
    with pytest.raises(WindowError):
        damage(config, snapshot, ["golf"], ["floods"], "history", 2024)


def test_damage_endpoint(api_client, config, snapshot):
    params = {"hubs": ["golf"], "measures": ["floods", "hurricanes"]}
    resp = api_client.get("/v1/damage", params=params, headers=H)
    assert resp.status_code == 200
    assert resp.json() == damage(config, snapshot, ["golf"], ["floods", "hurricanes"]).model_dump(mode="json")
    assert resp.content == api_client.get("/v1/damage", params=params, headers=H).content
    assert api_client.get("/v1/damage", params=params).status_code == 401
    bad = api_client.get("/v1/damage", params={"hubs": "golf", "measures": "snow_days_measurable"}, headers=H)
    assert bad.status_code == 404 and bad.json()["valid"] == list(config.settings.damage.measures)
    bad = api_client.get("/v1/damage", params={"hubs": "nowhere"}, headers=H)
    assert bad.status_code == 404 and "golf" in bad.json()["valid"]


def test_module_docstring_states_the_rules():
    doc = damage_mod.__doc__
    assert "never $0" in doc and "D12" in doc and "D13" in doc
