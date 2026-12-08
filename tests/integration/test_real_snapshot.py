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
            assert f.coverage is not None and f.coverage.seasons_total == 30
            assert f.source.dataset


def test_d18_hubs_without_enough_snowfall_are_not_ranked(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter")
    assert {nr.hub_id for nr in r.not_ranked} == {"seattle", "atlanta", "miami"}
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
    # Miami is not ranked in winter (D18): its reason, not a position
    miami = explain(cfg, snap, "miami")
    assert miami.hub_a.status == "not_ranked" and "insufficient snowfall data" in miami.hub_a.not_ranked_reason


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
    """US4: both hubs get hurricane and flood figures with sources, although Miami has too little
    snowfall data to be ranked in the winter or all-hazards views (D18, D26)."""
    from northline.engine.compare import compare

    cfg, snap = real
    c = compare(cfg, snap, ["miami", "houston"], ["hurricane", "flood"])
    hurr, flood = c.measures
    assert [f.value for f in hurr.figures] == pytest.approx([3 / 30, 2 / 30])  # hits per year, 1996-2025
    assert [st.name for st in hurr.figures[1].source.storms] == ["IKE", "BERYL"]
    assert all(f.status == "ok" and f.source.record_ids for f in flood.figures)
    assert "miami" in {nr.hub_id for nr in rank(cfg, snap, "all").not_ranked}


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
