"""Winter ranking on the committed real NOAA snapshot (T021). Offline: reads data/snapshots only."""

from pathlib import Path

import pytest

from northline.config import load_config
from northline.engine.ranking import rank
from northline.snapshot import current_snapshot, open_snapshot

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = ROOT / "data" / "snapshots"


@pytest.fixture(scope="module")
def real():
    snap_id = current_snapshot(SNAPSHOTS)
    assert snap_id, "the real snapshot is committed under data/snapshots"
    return load_config(ROOT / "config"), open_snapshot(SNAPSHOTS / snap_id)


def test_snapshot_matches_config(real):
    cfg, snap = real
    assert snap.manifest["config_version"] == cfg.version, "rebuild the snapshot after changing config"


def test_winter_ranking_covers_all_twelve_hubs(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter")
    ranked = [row.hub_id for row in r.rows] + [nr.hub_id for nr in r.not_ranked]
    assert sorted(ranked) == sorted(h.id for h in cfg.hubs) and len(ranked) == 12
    for entry in list(r.rows) + list(r.not_ranked):
        for f in entry.figures:
            if f.status == "not_applicable":  # Miami's snow (D29)
                assert (entry.hub_id, f.measure_id) == ("miami", "snow_days") and f.coverage is None
                continue
            assert f.coverage is not None and f.coverage.seasons_total == 30
            assert f.source.dataset


def test_d18_hubs_without_enough_snowfall_are_not_ranked(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter")
    assert {nr.hub_id for nr in r.not_ranked} == {"seattle"}  # Atlanta and Miami: D29
    assert {nr.hub_id for nr in rank(cfg, snap, "all").not_ranked} == {"seattle"}
    for nr in r.not_ranked:
        assert nr.reason.startswith("insufficient snowfall data:") and "(24 needed)" in nr.reason
        assert [m.measure_id for m in nr.missing] == ["snow_days"]
    # D17: the hubs moved to a nearby station are ranked
    assert {"denver", "memphis", "los_angeles"} <= {row.hub_id for row in r.rows}


def test_d18_without_snow_ranks_all_twelve(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter", exclude_hazards=["snow"])
    assert r.not_ranked == [] and len(r.rows) == 12


def test_d16_station_and_county_shown_for_every_hub(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter")
    notes = {}
    for entry in list(r.rows) + list(r.not_ranked):
        loc = entry.location
        assert loc.station_id and loc.station_county and loc.event_county
        assert all(f.location == loc for f in entry.figures)
        notes[entry.hub_id] = loc.note
    assert {h for h, n in notes.items() if n} == {"chicago", "kansas_city", "atlanta"}
    assert "DuPage County, IL" in notes["chicago"] and "Cook County, IL" in notes["chicago"]


def test_midwest_is_exactly_the_four_hubs(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter", region="midwest")
    assert {row.hub_id for row in r.rows} == {"chicago", "minneapolis", "kansas_city", "columbus"}


def test_no_ranked_hub_has_a_measure_below_the_completeness_rule(real):
    cfg, snap = real
    for row in rank(cfg, snap, "winter").rows:
        for f in row.figures:
            assert f.status != "insufficient_data"
            if f.status == "not_applicable":
                continue
            assert f.coverage.seasons_used / f.coverage.seasons_total >= cfg.settings.completeness.min_season_share


def test_real_ranking_is_deterministic(real):
    cfg, snap = real
    first = rank(cfg, snap, "winter", region="midwest").model_dump_json()
    assert all(rank(cfg, snap, "winter", region="midwest").model_dump_json() == first for _ in range(5))


def test_why_is_chicago_above_kansas_city(real):
    """US2 scenario 1 on real data: the explanation uses the ranking's figures and reproduces the order."""
    from northline.engine.explain import explain

    cfg, snap = real
    r = rank(cfg, snap, "winter")
    rows = {row.hub_id: row for row in r.rows}
    e = explain(cfg, snap, "chicago", "kansas_city")
    assert e.higher_hub == ("chicago" if rows["chicago"].rank < rows["kansas_city"].rank else "kansas_city")
    for line in e.measures:
        assert line.hub_a.figure == next(f for f in rows["chicago"].figures if f.measure_id == line.measure_id)
        assert line.hub_b.figure == next(f for f in rows["kansas_city"].figures if f.measure_id == line.measure_id)
        assert line.hub_a.figure.location.note  # D16: Chicago's station is outside its event county
    total_a = sum(ln.weight * ln.hub_a.scaled for ln in e.measures)
    total_b = sum(ln.weight * ln.hub_b.scaled for ln in e.measures)
    assert (total_a > total_b) == (e.higher_hub == "chicago")
    # Seattle is not ranked in winter (D18): its reason, not a position
    seattle = explain(cfg, snap, "seattle")
    assert seattle.hub_a.status == "not_ranked" and "insufficient snowfall data" in seattle.hub_a.not_ranked_reason


def test_denver_snow_days_last_year_equals_a_direct_count(real):
    """US3 scenario 1 on real data: calendar 2025 at Denver's station, missing days reported."""
    from northline.engine.measures import lookup

    cfg, snap = real
    lk = lookup(cfg, snap, "denver", ["snow_days"], "calendar_year")
    (f,) = lk.figures
    hub = cfg.hub("denver")
    hits, valid = snap.conn.execute(
        "SELECT SUM(CASE WHEN value >= 1.0 THEN 1 ELSE 0 END), COUNT(value) FROM daily_obs"
        " WHERE station_id = ? AND element = 'SNOW' AND date BETWEEN '2025-01-01' AND '2025-12-31'",
        (hub.station_id,),
    ).fetchone()
    assert lk.query.year == 2025 and f.period.description == "calendar year 2025 (2025-01-01 to 2025-12-31)"
    assert (f.coverage.valid_days, f.coverage.missing_days) == (valid, 365 - valid)
    assert f.status == "ok" and f.value == hits
    assert "winter 2025-26 (2025-11-01 to 2026-03-31)" in [o.description for o in lk.alternatives]


def test_hurricane_hits_match_the_configured_applicability(real):
    """T038, D7: HURDAT2 hits are computed for every hub; only Miami and Houston have any."""
    cfg, snap = real
    rows = snap.conn.execute(
        "SELECT hub_id, storm_name, year FROM hurricane_hits ORDER BY hub_id, hit_time"
    ).fetchall()
    hit_hubs = {r[0] for r in rows}
    applicable = {h.id for h in cfg.hubs if "hurricane" not in h.hazards_not_applicable}
    assert applicable == {"miami", "houston"} and hit_hubs <= applicable
    assert [(r[1], r[2]) for r in rows if r[0] == "houston"] == [("IKE", 2008), ("BERYL", 2024)]
    assert [(r[1], r[2]) for r in rows if r[0] == "miami"] == [("IRENE", 1999), ("KATRINA", 2005), ("WILMA", 2005)]
    h = snap.manifest["sources"]["hurdat2"]
    assert h["first_year"] <= 1996 and h["last_year"] >= 2025  # the whole 1996-2025 window is covered


def test_miami_vs_houston_for_hurricanes_and_flooding(real):
    """US4: both hubs get hurricane and flood figures with sources (D26); Miami is also ranked in
    the all-hazards view, with snow not applicable (D29)."""
    from northline.engine.compare import compare

    cfg, snap = real
    c = compare(cfg, snap, ["miami", "houston"], ["hurricane", "flood"])
    hurr, flood = c.measures
    assert [f.value for f in hurr.figures] == pytest.approx([3 / 30, 2 / 30])  # hits per year, 1996-2025
    assert [st.name for st in hurr.figures[1].source.storms] == ["IKE", "BERYL"]
    assert all(f.status == "ok" and f.source.record_ids for f in flood.figures)
    miami = next(row for row in rank(cfg, snap, "all").rows if row.hub_id == "miami")
    assert miami.scaled["snow_days"] == "not_applicable"


def test_dallas_is_explained_against_the_all_hazards_ranking(real):
    """D10: Dallas is second in the all-hazards ranking, driven by heat days and severe storms,
    and sixth in the winter ranking."""
    from northline.engine.explain import explain

    cfg, snap = real
    e = explain(cfg, snap, "dallas", group="all")
    assert e.hub_a.rank == 2 and e.drivers[:2] == ["heat_days", "severe_storms"]
    assert explain(cfg, snap, "dallas").hub_a.rank == 6


def test_hurricane_damage_follows_the_counted_storms(real):
    """D12: Houston's hurricane damage is only from records matched to its HURDAT2 hits; Beryl
    (2024) has no NWS Houston records in the current Storm Events file and shows 0 records."""
    from northline.engine.damage import damage

    cfg, snap = real
    (houston,) = damage(cfg, snap, ["houston"], ["hurricanes"]).reports
    assert [(s.name, s.events_matched) for s in houston.storms] == [("IKE", 1), ("BERYL", 0)]
    assert all(e.storm_name == "IKE" for e in houston.events)
    assert houston.records_not_included.reasons.get("outside_window", 0) > 0
    (chicago,) = damage(cfg, snap, ["chicago"], ["hurricanes"]).reports
    assert chicago.status == "not_applicable"


def test_d29_atlanta_snowfall_with_its_backup_station(real):
    """Atlanta's airport has snowfall for 21 of 30 winters; Jonesboro fills only the blank days."""
    from northline.engine.measures import figure

    cfg, snap = real
    f = figure(cfg, snap, "atlanta", "snow_days")
    assert f.status == "ok" and f.coverage.seasons_used == 30
    b = f.source.backup_station
    assert (b.station_id, b.station_county, b.distance_km) == ("USC00094700", "Clayton County, GA", 13.7)
    airport_valid = snap.conn.execute(
        "SELECT COUNT(value) FROM daily_obs WHERE station_id = 'USW00013874' AND element = 'SNOW'"
        " AND date BETWEEN '1996-11-01' AND '2026-03-31' AND CAST(substr(date, 6, 2) AS INT) IN (11, 12, 1, 2, 3)"
    ).fetchone()[0]
    assert f.coverage.valid_days == airport_valid + b.days_filled  # the airport's own values are never replaced
    # no other hub uses a backup station; Seattle stays not ranked (D18), Miami's snow is not applicable
    assert [h.id for h in cfg.hubs if h.backup_station] == ["atlanta"]
    m = figure(cfg, snap, "miami", "snow_days")
    assert m.status == "not_applicable" and "20,589 days" in m.source.reason


def test_d31_office_months_without_records(real):
    """HGX July 2024 (Beryl), FWD October 2023 and MFL January 2025 have no records at all."""
    from northline.engine.damage import damage
    from northline.engine.measures import figure

    cfg, snap = real
    for hub, month in (("houston", "2024-07"), ("dallas", "2023-10"), ("miami", "2025-01")):
        f = figure(cfg, snap, hub, "floods")
        assert month in f.coverage.office_gaps.months and "office_months_without_records" in f.flags
        assert "not confirmed" in f.coverage.note
        n = snap.conn.execute("SELECT records FROM office_months WHERE wfo = ? AND month = ?", (cfg.hub(hub).wfo, month)).fetchone()
        assert tuple(n) == (0,)
    (h,) = damage(cfg, snap, ["houston"], ["hurricanes"]).reports
    beryl = next(s for s in h.storms if s.name == "BERYL")
    assert beryl.hit_month_without_office_records and beryl.events_matched == 0
    assert "BERYL (2024-07-08)" in h.coverage_note
    ike = next(s for s in h.storms if s.name == "IKE")
    assert not ike.hit_month_without_office_records


def test_d53_midwest_winter_view_names_each_office(real):
    """The demo question "Which Midwest hubs get hit worst in winter": each hub's ice-storm figure
    names its NWS office and N of M months, so the answer can say which hub and how many."""
    from northline.assistant.tools import dispatch

    cfg, snap = real
    view = dispatch(cfg, snap, "rank_hubs", {"group": "winter", "region": "midwest"}).output
    gaps = {row["hub_id"]: row["figures"]["ice_storms"]["office_gaps"] for row in view["ranked"]}
    assert gaps == {
        "minneapolis": {"office": "MPX", "months_without_records": 20, "months_in_window": 150},
        "kansas_city": {"office": "EAX", "months_without_records": 17, "months_in_window": 150},
        "chicago": {"office": "LOT", "months_without_records": 21, "months_in_window": 150},
        "columbus": {"office": "ILN", "months_without_records": 15, "months_in_window": 150},
    }
    assert all(gaps[h]["office"] == cfg.hub(h).wfo for h in gaps)


def test_d65_miami_vs_houston_for_flooding_says_miamis_reporting_change(real):
    """One of the brief's questions: the comparison shows Miami's flood figure with the change
    found in the design.md check (Coastal Flood records from 2015), and Houston's without one."""
    from northline.assistant.tools import dispatch

    cfg, snap = real
    res = dispatch(cfg, snap, "compare_hubs", {"hub_ids": ["miami", "houston"], "hazards": ["hurricane", "flood"]})
    assert res.ok and len(res.notes) == 1 and res.notes[0].startswith("Reporting change: Miami's flood records changed from 2015")
    floods = next(m for m in res.result["measures"] if m["measure_id"] == "floods")
    by_hub = {f["hub_id"]: f for f in floods["figures"]}
    assert by_hub["miami"]["reporting_change"]["start_year"] == 2015 and by_hub["houston"]["reporting_change"] is None
