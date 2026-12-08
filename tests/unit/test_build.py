"""Snapshot build with stubbed sources (T010): manifest, coverage, atomic publish, failure. No network."""

import gzip
import json

import pytest

from northline.config import load_config
from northline.refresh.build import Download, SourceFailed, build_snapshot
from northline.snapshot import current_snapshot, list_snapshots, open_snapshot
from tests.fixtures.build_fixture import CONFIG_DIR

STATIONS_TXT = "\n".join(
    f"FX00000000{i}  4{i}.0000  -8{i}.0000  200.0 IL {name.upper()} TEST AP"
    for i, name in enumerate(["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"], start=1)
)
CSV_HEADER = '"STATION","DATE","LATITUDE","LONGITUDE","ELEVATION","NAME","SNOW","SNOW_ATTRIBUTES","TMAX","TMAX_ATTRIBUTES","TMIN","TMIN_ATTRIBUTES"'
STATION_CSV = "\n".join([CSV_HEADER] + [f'"X","2021-01-{d:02d}","1","2","3","N","25",",,7","100",",,7","-178",",,7"' for d in range(1, 11) if d != 5])
EVENTS_COLUMNS = "BEGIN_YEARMONTH,BEGIN_DAY,END_YEARMONTH,END_DAY,EPISODE_ID,EVENT_ID,STATE,STATE_FIPS,EVENT_TYPE,CZ_TYPE,CZ_FIPS,CZ_NAME,DAMAGE_PROPERTY,DAMAGE_CROPS"
EVENTS_CSV = EVENTS_COLUMNS + "\n202102,10,202102,11,1,501,ILLINOIS,17,Ice Storm,Z,5,ALPHA NORTH,10.00K,\n"

# golf is at 26.0 N, 80.0 W and hotel at 25.8 N, 80.3 W in the fixture config; the storm passes
# over golf at 100 kt and about 20 nmi from hotel
HURDAT2 = (
    "AL011850, OLD, 1,\n18500801, 0000, , HU, 10.0N, 40.0W, 80, -999\n"
    "AL012022, ALPHA, 2,\n20220928, 0000, , HU, 26.0N, 78.0W, 100, -999\n"
    "20220928, 0600, , HU, 26.0N, 82.0W, 100, -999\n"
)


def make_fetch(fail_on: str | None = None):
    def fetch(url: str) -> Download:
        if fail_on and fail_on in url:
            raise SourceFailed(url, "HTTP 503")
        if url.endswith("ghcnd-stations.txt"):
            data = STATIONS_TXT.encode()
        elif url.endswith(".csv") and "global-historical" in url:
            data = STATION_CSV.encode()
        elif url.endswith("csvfiles/"):
            data = b'<a href="StormEvents_details-ftp_v1.0_d2021_c20260101.csv.gz">x</a>'
        elif url.endswith(".csv.gz"):
            data = gzip.compress(EVENTS_CSV.encode())
        elif url.endswith("hurdat/"):
            data = b'<a href="hurdat2-1851-2025-092326.txt">x</a> <a href="hurdat2-1851-2024-040425.txt">x</a>'
        elif url.endswith("hurdat2-1851-2025-092326.txt"):
            data = HURDAT2.encode()
        else:
            raise AssertionError(url)
        return Download(url, data, "0" * 64, "2026-12-01T00:00:00Z")

    return fetch


def test_build_publishes_snapshot_with_manifest(tmp_path):
    cfg = load_config(CONFIG_DIR)
    report = build_snapshot(cfg, tmp_path, make_fetch(), log=lambda s: None)
    snap = open_snapshot(tmp_path / report.snapshot_id)
    m = snap.manifest
    assert m["config_version"] == cfg.version
    assert m["data_as_of"] == "2021-01-10"  # earliest of the sources' last dates
    assert set(m["sources"]["ghcn_daily"]["stations"]) == {f"FX00000000{i}" for i in range(1, 9)}
    assert snap.conn.execute("SELECT event_id, hub_id, damage_property_usd FROM events").fetchall()[0][:] == (501, "alpha", 10000.0)
    loaded = dict(snap.conn.execute("SELECT year, loaded FROM event_years").fetchall())
    assert loaded[2021] == 1 and loaded[2022] == 0
    # a day with no report (Jan 5) is a row with NULL, never zero
    assert snap.conn.execute(
        "SELECT COUNT(*) FROM daily_obs WHERE station_id='FX000000001' AND element='SNOW' AND value IS NULL"
    ).fetchone()[0] > 0
    cov = snap.conn.execute(
        "SELECT valid_days, expected_days FROM coverage_report WHERE hub_id='alpha' AND measure_id='snow_days' AND season='2020-21'"
    ).fetchone()
    assert cov[0] == 9
    # HURDAT2: the newest file, its storm years, and one hit for golf
    h = m["sources"]["hurdat2"]
    assert h["url"].endswith("hurdat2-1851-2025-092326.txt") and (h["first_year"], h["last_year"]) == (1850, 2022)
    assert [tuple(r) for r in snap.conn.execute("SELECT storm_id, hub_id, closest_nmi, hit_time FROM hurricane_hits")] == [
        ("AL012022", "golf", 0.0, "2022-09-28T03:00Z"), ("AL012022", "hotel", 20.2, "2022-09-28T03:00Z"),
    ]
    json.dumps(m)  # manifest is plain JSON


def test_failed_source_keeps_current_snapshot(tmp_path):
    cfg = load_config(CONFIG_DIR)
    first = build_snapshot(cfg, tmp_path, make_fetch(), log=lambda s: None)
    with pytest.raises(SourceFailed, match="csvfiles"):
        build_snapshot(cfg, tmp_path, make_fetch(fail_on="csvfiles"), log=lambda s: None)
    assert list_snapshots(tmp_path) == [first.snapshot_id]
    assert current_snapshot(tmp_path) == first.snapshot_id


def test_station_name_mismatch_fails(tmp_path):
    cfg = load_config(CONFIG_DIR)

    def fetch(url):
        if url.endswith("ghcnd-stations.txt"):
            return Download(url, STATIONS_TXT.replace("ALPHA TEST AP", "ALPHA OTHER").encode(), "0" * 64, "x")
        return make_fetch()(url)

    with pytest.raises(SourceFailed, match="differs"):
        build_snapshot(cfg, tmp_path, fetch, log=lambda s: None)
    assert list_snapshots(tmp_path) == []
