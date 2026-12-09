"""Snowfall gaps and Storm Events gaps (D29, D31, D53).

D29: a hazard that cannot occur at a hub is configured as not applicable with its reason, and a
backup station fills only the days the hub's station leaves blank. D31: months in which a hub's
NWS office has no Storm Events records at all are listed on every Storm Events figure and damage
block they fall in. Expected values come from the fixture design in tests/fixtures/build_fixture.py.
"""

import json
import shutil
import sqlite3
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from northline.assistant.providers.scripted import ScriptedTurn
from northline.assistant.template import lookup_text
from northline.assistant.tools import dispatch
from northline.config import load_config
from northline.engine.damage import damage
from northline.engine.measures import figure, lookup
from northline.engine.ranking import rank
from northline.snapshot import open_snapshot
from tests.fixtures.build_fixture import CONFIG_DIR, EXPECTED, OFFICE_GAPS, SNAPSHOT_ID, STATIONS

BACKUP = "FX000000099"


def _copy_config(tmp_path, name, edit):
    cfg_dir = tmp_path / name
    shutil.copytree(CONFIG_DIR, cfg_dir)
    hubs = cfg_dir / "hubs.toml"
    hubs.write_text(edit(hubs.read_text()))
    return cfg_dir


def _copy_snapshot(snapshots_root, tmp_path, name, statements):
    dest = tmp_path / name / SNAPSHOT_ID
    shutil.copytree(snapshots_root / SNAPSHOT_ID, dest)
    conn = sqlite3.connect(dest / "weather.sqlite")
    for sql, params in statements:
        if isinstance(params, list):
            conn.executemany(sql, params)
        else:
            conn.execute(sql, params)
    conn.commit()
    conn.close()
    return open_snapshot(dest)


def _hub_block(text: str, hub_id: str) -> tuple[int, int]:
    start = text.index(f'id = "{hub_id}"')
    end = text.find("[[", start)
    return start, len(text) if end == -1 else end


def _add_to_hub(text: str, hub_id: str, lines: str) -> str:
    start, end = _hub_block(text, hub_id)
    block = text[start:end].rstrip("\n") + "\n" + lines + "\n\n"
    return text[:start] + block + text[end:]


# ---------------------------------------------------------------- D29: not applicable with a reason


@pytest.fixture
def hotel_without_snow(tmp_path):
    def edit(text):
        start, end = _hub_block(text, "hotel")
        block = text[start:end].replace('hazards_not_applicable = []', 'hazards_not_applicable = ["snow"]')
        block = block.rstrip("\n") + '\nnot_applicable_reasons = { snow = "No snowfall of 1 inch or more on record." }\n\n'
        return text[:start] + block + text[end:]

    return load_config(_copy_config(tmp_path, "config_hotel", edit))


def test_d29_snow_not_applicable_ranks_the_miami_like_hub(config, snapshot, hotel_without_snow):
    cfg = hotel_without_snow
    base = rank(config, snapshot, "winter")
    r = rank(cfg, snapshot, "winter")
    hotel = next(row for row in r.rows if row.hub_id == "hotel")
    assert hotel.scaled["snow_days"] == "not_applicable" and "not_applicable:snow_days" in hotel.flags
    assert [nr.hub_id for nr in r.not_ranked] == ["echo"]  # the LA-like blank stays not ranked (D18)
    # the other hubs keep their scores: scaling divides by the highest hub with data (D18, D19)
    assert {row.hub_id: row.score for row in r.rows if row.hub_id != "hotel"} == {row.hub_id: row.score for row in base.rows}
    f = figure(cfg, snapshot, "hotel", "snow_days")
    assert f.status == "not_applicable" and f.value is None and f.source.reason.startswith("No snowfall")
    assert "hotel" in {row.hub_id for row in rank(cfg, snapshot, "all").rows}
    assert "hotel" in EXPECTED["all_not_ranked"]  # without D29 it is not ranked


def test_d29_reason_reaches_the_model_and_the_template(snapshot, hotel_without_snow):
    res = dispatch(hotel_without_snow, snapshot, "get_hub_figures", {"hub_id": "hotel", "measures": ["snow_days"]})
    (fig,) = res.output["figures"]
    assert fig["value"] == "not applicable" and fig["not_applicable_because"].startswith("No snowfall")
    assert "not applicable (No snowfall of 1 inch or more on record.)" in lookup_text(res.result)


def test_d29_config_rejects_bad_backup_and_stray_reasons(tmp_path):
    with pytest.raises(ValidationError, match="not_applicable_reasons for applicable hazards"):
        load_config(_copy_config(tmp_path, "c1", lambda t: _add_to_hub(t, "alpha", 'not_applicable_reasons = { snow = "x" }')))
    own = (
        f'backup_station = {{ station_id = "{STATIONS["alpha"]}", station_name = "X", station_county_fips = "17001",'
        ' station_county_name = "X", lat = 0.0, lon = 0.0, distance_km = 1.0, elements = ["SNOW"] }'
    )
    with pytest.raises(ValidationError, match="backup_station is the hub's own station"):
        load_config(_copy_config(tmp_path, "c2", lambda t: _add_to_hub(t, "alpha", own)))


# ---------------------------------------------------------------- D29: backup station


def _backup_line(hub_county="Echo County, CA"):
    return (
        f'backup_station = {{ station_id = "{BACKUP}", station_name = "BACKUP TEST", station_county_fips = "06001",'
        f' station_county_name = "{hub_county}", lat = 0.0, lon = 0.0, distance_km = 12.5, elements = ["SNOW"] }}'
    )


@pytest.fixture
def with_backup(tmp_path, snapshots_root):
    """echo (no snowfall at all) and alpha (a few blank days) get a backup station that reports
    2.0 in on every 10 January and 0 on every other day."""
    cfg_dir = _copy_config(tmp_path, "config_backup", lambda t: _add_to_hub(_add_to_hub(t, "echo", _backup_line()), "alpha", _backup_line()))
    rows = []
    d = date(2021, 1, 1)
    while d <= date(2026, 11, 30):
        rows.append((BACKUP, d.isoformat(), "SNOW", 2.0 if (d.month, d.day) == (1, 10) else 0.0, None, None, None))
        d += timedelta(1)
    snap = _copy_snapshot(snapshots_root, tmp_path, "snap_backup", [("INSERT INTO daily_obs VALUES (?, ?, ?, ?, ?, ?, ?)", rows)])
    return load_config(cfg_dir), snap


def test_d29_backup_fills_only_blank_days(config, snapshot, with_backup):
    cfg, snap = with_backup
    echo = figure(cfg, snap, "echo", "snow_days")
    assert echo.status == "ok" and echo.value == 1.0  # one 2.0 in day per winter, all from the backup
    b = echo.source.backup_station
    assert (b.station_id, b.distance_km, b.days_filled) == (BACKUP, 12.5, echo.coverage.expected_days)
    assert echo.coverage.missing_days == 0
    # alpha keeps every value its own station reported; only its blank days come from the backup
    base, filled = figure(config, snapshot, "alpha", "snow_days"), figure(cfg, snap, "alpha", "snow_days")
    assert filled.source.backup_station.days_filled == base.coverage.missing_days > 0
    assert filled.coverage.missing_days == 0
    for old, new in zip(base.seasons, filled.seasons):
        if old.counted:
            assert new.value >= old.value  # filled days can only add, never replace a reported value
    # the LA-like hub is ranked once its snowfall is known, and the reason it was not ranked is gone
    assert "echo" in {row.hub_id for row in rank(cfg, snap, "winter").rows}


def test_d29_backup_is_named_everywhere(with_backup):
    cfg, snap = with_backup
    res = dispatch(cfg, snap, "get_hub_figures", {"hub_id": "echo", "measures": ["snow_days"]})
    (fig,) = res.output["figures"]
    # 5 winters of 151, 151, 152, 151 and 151 days, all blank at echo
    assert fig["filled_from"].startswith("756 days the station left blank filled from FX000000099 BACKUP TEST")
    assert f"filled from {BACKUP} BACKUP TEST (12.5 km away)" in lookup_text(res.result)
    # damage matching uses the same days (D13): echo's Winter Weather record on 2023-01-10 now matches
    (blk,) = damage(cfg, snap, ["echo"], ["snow_days"]).reports
    assert blk.status == "ok" and [(e.event_id, e.matched_day) for e in blk.events] == [(3004, "2023-01-10")]
    assert BACKUP in blk.source["matched_to"]


# ---------------------------------------------------------------- D31: office months without records


def test_d31_fixture_design():
    assert OFFICE_GAPS == {("FXG", "2023-07"), ("FXA", "2024-12")}


def test_d31_gap_months_on_storm_events_figures(config, snapshot):
    golf = figure(config, snapshot, "golf", "floods")  # calendar years 2021-2025, 2021 not loaded
    g = golf.coverage.office_gaps
    assert (g.wfo, g.months, g.months_in_window) == ("FXG", ["2023-07"], 48)
    assert g.usual_records == {"2023-07": 3.0}  # D35, see test_d31_gaps_reach_the_model_and_the_template
    assert "office_months_without_records" in golf.flags and "not confirmed" in golf.coverage.note
    for hub in ("alpha", "bravo"):  # one office, one gap month in the 2024-25 winter
        ice = figure(config, snapshot, hub, "ice_storms")
        assert ice.coverage.office_gaps.months == ["2024-12"] and ice.coverage.office_gaps.months_in_window == 20
    clean = figure(config, snapshot, "charlie", "ice_storms")
    assert clean.coverage.office_gaps.months == [] and "office_months_without_records" not in clean.flags
    assert "not confirmed" not in clean.coverage.note
    # a window without the gap month has none; station and hurricane figures have no office gaps
    assert figure(config, snapshot, "golf", "floods", "calendar_year", 2024).coverage.office_gaps.months == []
    assert figure(config, snapshot, "golf", "hurricanes").coverage.office_gaps is None
    assert figure(config, snapshot, "alpha", "snow_days").coverage.office_gaps is None


def test_d31_gaps_never_change_a_count_or_a_score(config, snapshot):
    assert figure(config, snapshot, "golf", "floods").value == EXPECTED["flood_days_avg"]["golf"]
    r = rank(config, snapshot, "all")
    assert {row.hub_id: row.score for row in r.rows} == EXPECTED["all_scores"]
    golf = next(row for row in r.rows if row.hub_id == "golf")
    assert "office_months_without_records:floods" in golf.flags


def test_d31_gaps_reach_the_model_and_the_template(config, snapshot):
    res = dispatch(config, snapshot, "get_hub_figures", {"hub_id": "golf", "measures": ["floods"]})
    (fig,) = res.output["figures"]
    assert fig["coverage"]["office_gaps"] == {
        "office": "FXG", "months_without_records": 1, "months_in_window": 48, "months": ["2023-07"],
        # D35: FXG's Julys 2022-2026 have 3, 0, 3, 3 and 3 records (fixture design): median 3
        "usual_records_that_month": {"2023-07": 3.0},
        "meaning": "missing from the database or a quiet month; a 0 there is not confirmed; the usual count "
        "is context, not proof",
    }
    assert "NWS office FXG has no records at all in 1 of 48 months (2023-07, usually 3), so a 0 there is not confirmed" in lookup_text(
        res.result
    )


def test_d31_damage_blocks_carry_the_gaps(config, snapshot):
    (floods,) = damage(config, snapshot, ["golf"], ["floods"]).reports
    assert floods.office_gaps.months == ["2023-07"] and "FXG" in floods.coverage_note
    (one_year,) = damage(config, snapshot, ["golf"], ["floods"], "calendar_year", 2024).reports
    assert one_year.office_gaps.months == [] and one_year.coverage_note is None
    (na,) = damage(config, snapshot, ["alpha"], ["hurricanes"]).reports
    assert na.status == "not_applicable" and na.office_gaps is None and na.coverage_note is None


def test_d31_a_hit_in_a_month_without_records_is_named(config, snapshots_root, tmp_path):
    """The Beryl case: the office's records for the hit month are missing, so the storm has no
    matching damage records; the block says so instead of implying no damage."""
    snap = _copy_snapshot(
        snapshots_root, tmp_path, "snap_beryl",
        [("DELETE FROM events WHERE event_id = 2704", ()),
         ("UPDATE office_months SET records = 0 WHERE wfo = 'FXG' AND month = '2024-10'", ())],
    )
    (h,) = damage(config, snap, ["golf"], ["hurricanes"]).reports
    flags = {s.name: (s.events_matched, s.hit_month_without_office_records) for s in h.storms}
    assert flags == {"ALPHA": (2, False), "BRAVO": (0, True), "CHARLIE": (0, True)}
    assert "BRAVO (2024-10-09), CHARLIE (2024-10-11)" in h.coverage_note
    assert "no matching records there does not mean no damage" in h.coverage_note
    view = dispatch(config, snap, "get_reported_damage", {"hub_ids": ["golf"], "measures": ["hurricanes"]}).output
    assert view["reports"][0]["coverage_note"] == h.coverage_note
    assert lookup(config, snap, "golf", ["hurricanes"]).figures[0].value == EXPECTED["hurricane_avg"]["golf"]


def test_d33_csv_carries_the_coverage_columns(api_client, snapshots_root, tmp_path):
    """Priya and Rob work from the export: the backup station, the not-applicable reason and the
    months with no office records are on the rows of the figures they describe."""
    import csv
    import io

    from northline.api.csv_export import COLUMNS

    assert COLUMNS[-9:-2] == [  # D65 appended the two reporting-change columns after these
        "not_applicable_reason", "backup_station", "backup_days_filled",
        "nws_office", "office_months_without_records", "office_months_in_window", "office_gap_months",
    ]
    text = api_client.get("/v1/rankings/all.csv", headers={"Authorization": "Bearer token-one"}).text
    rows = {(r["hub_id"], r["measure_id"]): r for r in csv.DictReader(io.StringIO(text))}
    golf = rows[("golf", "floods")]
    assert (golf["nws_office"], golf["office_months_without_records"], golf["office_months_in_window"]) == ("FXG", "1", "48")
    assert golf["office_gap_months"] == "2023-07 (usually 3)"
    alpha = rows[("alpha", "ice_storms")]
    # FXA's Decembers 2022-2025: 3 + alpha's 2022-12 record, 3 + bravo's 2023-12 record, the designed
    # gap, 3 (December 2026 is after the last record): 4, 4, 0, 3, median 3.5
    assert alpha["office_gap_months"] == "2024-12 (usually 3.5)" and alpha["office_months_in_window"] == "20"
    clean = rows[("charlie", "ice_storms")]
    assert (clean["nws_office"], clean["office_months_without_records"], clean["office_gap_months"]) == ("FXC", "0", "")
    snow = rows[("alpha", "snow_days")]  # a station measure: no office columns, no backup in the fixture
    assert snow["nws_office"] == snow["backup_station"] == snow["not_applicable_reason"] == ""
    hurr = rows[("alpha", "hurricanes")]
    assert hurr["status"] == "not applicable" and hurr["not_applicable_reason"] == ""  # D7: no reason configured


def test_d33_csv_backup_and_reason_columns(with_backup, hotel_without_snow, snapshot):
    import csv
    import io

    from northline.api.csv_export import ranking_csv

    cfg, snap = with_backup
    rows = {(r["hub_id"], r["measure_id"]): r for r in csv.DictReader(io.StringIO(ranking_csv(rank(cfg, snap, "winter"))))}
    echo = rows[("echo", "snow_days")]
    assert echo["backup_station"] == "FX000000099 BACKUP TEST (Echo County, CA, 12.5 km)" and echo["backup_days_filled"] == "756"
    assert rows[("echo", "cold_days")]["backup_station"] == ""  # the backup covers SNOW only
    rows = {(r["hub_id"], r["measure_id"]): r for r in csv.DictReader(io.StringIO(ranking_csv(rank(hotel_without_snow, snapshot, "winter"))))}
    hotel = rows[("hotel", "snow_days")]
    assert hotel["status"] == "not applicable" and hotel["value"] == ""
    assert hotel["not_applicable_reason"] == "No snowfall of 1 inch or more on record."


# ---------------------------------------------------------------- D53: the office and N of M in the ranking view


def _figs(view, hub_id):
    return next(e for e in view["ranked"] + view["not_ranked"] if e["hub_id"] == hub_id)["figures"]


def test_d53_ranking_view_names_the_office_and_the_months(config, snapshot):
    """Demo review: the bare count ("office_months_without_records": 20) led to "ice-storm counts
    have office months without records", with no hub, office or N of M. The view now gives all three."""
    view = dispatch(config, snapshot, "rank_hubs", {"group": "winter"}).output
    for hub in ("alpha", "bravo"):  # one office, one gap month in the 20 winter months
        assert _figs(view, hub)["ice_storms"]["office_gaps"] == {"office": "FXA", "months_without_records": 1, "months_in_window": 20}
    assert "office_gaps" not in _figs(view, "charlie")["ice_storms"]
    assert "office_months_without_records" not in json.dumps(view)  # neither the bare count nor the flag
    assert view["office_gaps_meaning"].endswith("so a 0 there is not confirmed")
    floods = dispatch(config, snapshot, "rank_hubs", {"group": "all"}).output
    assert _figs(floods, "golf")["floods"]["office_gaps"] == {"office": "FXG", "months_without_records": 1, "months_in_window": 48}
    # the explanation uses the same figure view
    ex = dispatch(config, snapshot, "explain_ranking", {"group": "winter", "hub_id": "alpha"}).output
    (ice,) = [ln for ln in ex["measures"] if ln["id"] == "ice_storms"]
    assert ice["hub_a"]["figure"]["office_gaps"]["office"] == "FXA" and "office_gaps_meaning" in ex


def test_d53_no_meaning_when_no_figure_has_gaps(config, snapshot):
    view = dispatch(config, snapshot, "rank_hubs", {"group": "snow_days"}).output
    assert "office_gaps_meaning" not in view


def test_d53_a_sentence_naming_the_office_passes_the_number_guard(make_ask_client):
    text = "Alpha and Bravo share NWS office FXA, which has no records in 1 of 20 months, so an ice-storm 0 there is not confirmed."
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text=text)])
    a = client.post("/v1/ask", json={"question": "Which hubs get hit worst in winter?"}, headers={"Authorization": "Bearer token-one"}).json()
    assert a["narrative_source"] == "model" and a["narrative"] == text and a["guard"]["failed_numbers"] == []
