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
) + "\nFX000000099  40.0000  -80.0000  200.0 IL BACKUP TEST"
CSV_HEADER = '"STATION","DATE","LATITUDE","LONGITUDE","ELEVATION","NAME","SNOW","SNOW_ATTRIBUTES","TMAX","TMAX_ATTRIBUTES","TMIN","TMIN_ATTRIBUTES"'
STATION_CSV = "\n".join([CSV_HEADER] + [f'"X","2021-01-{d:02d}","1","2","3","N","25",",,7","100",",,7","-178",",,7"' for d in range(1, 11) if d != 5])
EVENTS_COLUMNS = "BEGIN_YEARMONTH,BEGIN_DAY,END_YEARMONTH,END_DAY,EPISODE_ID,EVENT_ID,STATE,STATE_FIPS,EVENT_TYPE,CZ_TYPE,CZ_FIPS,CZ_NAME,WFO,DAMAGE_PROPERTY,DAMAGE_CROPS"
# alpha's Ice Storm record from its office FXA, a Hail record from FXA elsewhere, and one from an
# office no hub uses (D31: office months count every record of the hubs' offices)
EVENTS_CSV = EVENTS_COLUMNS + (
    "\n202102,10,202102,11,1,501,ILLINOIS,17,Ice Storm,Z,5,ALPHA NORTH,FXA,10.00K,"
    "\n202102,12,202102,12,2,502,ILLINOIS,17,Hail,C,99,ELSEWHERE,FXA,,"
    "\n202101,12,202101,12,3,503,IOWA,19,Hail,C,1,FAR AWAY,ZZZ,,\n"
)
BACKUP_CSV = "\n".join([CSV_HEADER, '"X","2021-01-05","1","2","3","N","51",",,7","100",",,7","-178",",,7"'])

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
        elif url.endswith("FX000000099.csv"):
            data = BACKUP_CSV.encode()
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


def test_build_stores_backup_station_and_office_months(tmp_path):
    """D29: the backup station's listed elements are stored and fill only blank days in the
    coverage report; D31: every month of the loaded year up to the last record, per office."""
    import shutil

    cfg_dir = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, cfg_dir)
    hubs = cfg_dir / "hubs.toml"
    text = hubs.read_text()
    start = text.index('id = "alpha"')
    end = text.index("[[", start)
    line = (
        'backup_station = { station_id = "FX000000099", station_name = "BACKUP TEST", station_county_fips = "17001",'
        ' station_county_name = "Alpha County, IL", lat = 40.0, lon = -80.0, distance_km = 5.0, elements = ["SNOW"] }\n\n'
    )
    hubs.write_text(text[:start] + text[start:end].rstrip("\n") + "\n" + line + text[end:])
    cfg = load_config(cfg_dir)
    report = build_snapshot(cfg, tmp_path / "snaps", make_fetch(), log=lambda s: None)
    snap = open_snapshot(tmp_path / "snaps" / report.snapshot_id)
    stations = snap.manifest["sources"]["ghcn_daily"]["stations"]
    assert stations["FX000000099"]["backup_for"] == {"hub": "alpha", "elements": ["SNOW"]}
    assert {r[0] for r in snap.conn.execute("SELECT DISTINCT element FROM daily_obs WHERE station_id = 'FX000000099'")} == {"SNOW"}
    cov = snap.conn.execute(
        "SELECT valid_days FROM coverage_report WHERE hub_id='alpha' AND measure_id='snow_days' AND season='2020-21'"
    ).fetchone()
    assert cov[0] == 10  # alpha's own 9 days plus Jan 5 from the backup
    bravo = snap.conn.execute(
        "SELECT valid_days FROM coverage_report WHERE hub_id='bravo' AND measure_id='snow_days' AND season='2020-21'"
    ).fetchone()
    assert bravo[0] == 9  # no backup for bravo
    months = {(w, m): n for w, m, n in snap.conn.execute("SELECT wfo, month, records FROM office_months")}
    assert months[("FXA", "2021-02")] == 2 and months[("FXA", "2021-01")] == 0 and months[("FXG", "2021-02")] == 0
    assert ("FXA", "2021-03") not in months  # after the last record in the file
    assert not any(w == "ZZZ" for w, _ in months)
    assert report.office_gap_months["FXA"] == ["2021-01"] and report.hub_offices["alpha"] == {"FXA": 1}
