"""A refresh that fails leaves the current snapshot in use (T049, US8 scenarios 1 and 2, FR-016).

`northline refresh` is run through the CLI with downloads stubbed (no network): each source in
turn fails or returns a corrupt file; the command exits non-zero, names the source, removes its
temporary folder and leaves the published snapshots and the current one unchanged. With every
source stubbed, a new snapshot is published by atomic rename with a complete manifest.
"""

import gzip
import json

import pytest

from northline import cli
from northline.config import load_config
from northline.refresh import build
from northline.refresh.build import Download
from northline.snapshot import BUILDING_PREFIX, current_snapshot, list_snapshots, open_snapshot
from tests.fixtures.build_fixture import CONFIG_DIR
from tests.unit.test_build import make_fetch


def run_refresh(root, monkeypatch, fetch, capsys):
    monkeypatch.setattr(build, "make_fetcher", lambda *a, **k: fetch)
    code = cli.main(["--config", str(CONFIG_DIR), "--snapshots", str(root), "refresh", "--no-cache"])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def published(tmp_path, monkeypatch, capsys):
    """A snapshots folder with one good snapshot, built by the same command."""
    root = tmp_path / "snapshots"
    code, _, _ = run_refresh(root, monkeypatch, make_fetch(), capsys)
    assert code == 0
    return root


def corrupt(fetch, match: str, data: bytes):
    def f(url: str) -> Download:
        d = fetch(url)
        return Download(d.url, data, d.sha256, d.downloaded_utc) if match in url else d

    return f


@pytest.mark.parametrize(
    "fail_on,named",
    [
        ("ghcnd-stations.txt", "ghcnd-stations.txt"),  # the station list
        ("FX000000003.csv", "FX000000003"),  # one hub's GHCN-Daily file
        ("csvfiles/", "csvfiles"),  # the Storm Events index
        (".csv.gz", "StormEvents_details"),  # a Storm Events yearly file
        ("hurdat/", "hurdat"),  # the HURDAT2 listing
        ("hurdat2-1851-2025", "hurdat2"),  # the HURDAT2 file
    ],
)
def test_a_failed_download_keeps_the_current_snapshot(published, monkeypatch, capsys, fail_on, named):
    before = list_snapshots(published)
    code, out, err = run_refresh(published, monkeypatch, make_fetch(fail_on=fail_on), capsys)
    assert code != 0
    assert "refresh failed, current snapshot kept" in err and named in err
    assert list_snapshots(published) == before and current_snapshot(published) == before[-1]
    assert not [p for p in published.iterdir() if p.name.startswith(BUILDING_PREFIX)]
    snap = open_snapshot(published / before[-1])  # still opens and answers
    assert snap.conn.execute("SELECT COUNT(*) FROM daily_obs").fetchone()[0] > 0


@pytest.mark.parametrize(
    "match,data,named",
    [
        (".csv.gz", b"not gzip at all", "storm_events"),
        ("hurdat2-1851-2025", b"AL012022, BROKEN, 5,\n20220928, 0000\n", "hurdat2"),
        ("ghcnd-stations.txt", b"FX000000001  41.0000  -81.0000  200.0 IL SOMEWHERE ELSE", "ghcn_stations"),
    ],
)
def test_a_corrupt_file_keeps_the_current_snapshot(published, monkeypatch, capsys, match, data, named):
    before = list_snapshots(published)
    code, _, err = run_refresh(published, monkeypatch, corrupt(make_fetch(), match, data), capsys)
    assert code != 0 and named in err
    assert list_snapshots(published) == before
    assert not [p for p in published.iterdir() if p.name.startswith(BUILDING_PREFIX)]


def test_an_unexpected_error_also_keeps_the_current_snapshot(published, monkeypatch, capsys):
    """A bug in the build (not a source failure) is reported the same way, without a traceback."""
    before = list_snapshots(published)

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(build.SnapshotBuilder, "publish", boom)
    code, _, err = run_refresh(published, monkeypatch, make_fetch(), capsys)
    assert code != 0 and "refresh failed, current snapshot kept" in err and "disk full" in err
    assert list_snapshots(published) == before
    assert not [p for p in published.iterdir() if p.name.startswith(BUILDING_PREFIX)]


def test_a_good_refresh_publishes_atomically_with_a_complete_manifest(published, monkeypatch, capsys):
    before = list_snapshots(published)
    seen = []

    def watching(url: str) -> Download:
        # while the build runs, the new snapshot exists only as a hidden temporary folder
        if url.endswith("hurdat2-1851-2025-092326.txt"):
            seen.append((list_snapshots(published), [p.name for p in published.iterdir() if p.name.startswith(BUILDING_PREFIX)]))
        return make_fetch()(url)

    import time

    time.sleep(1.1)  # snapshot IDs have one-second resolution
    code, out, _ = run_refresh(published, monkeypatch, watching, capsys)
    assert code == 0
    after = list_snapshots(published)
    assert len(after) == len(before) + 1 and current_snapshot(published) == after[-1] and after[:-1] == before
    assert seen and seen[0][0] == before and seen[0][1] == [BUILDING_PREFIX + after[-1]]
    m = json.loads((published / after[-1] / "manifest.json").read_text())
    cfg = load_config(CONFIG_DIR)
    assert m["snapshot_id"] == after[-1] and m["config_version"] == cfg.version and m["data_as_of"]
    assert {"ghcn_daily", "storm_events", "hurdat2"} <= set(m["sources"])
    assert set(m["sources"]["ghcn_daily"]["stations"]) >= {h.station_id for h in cfg.hubs}
    assert m["sources"]["storm_events"]["files"]  # every loaded yearly file is listed
    assert set(m["coverage_summary"]) == {h.id for h in cfg.hubs}
    assert after[-1] in out  # the summary names the new snapshot


def test_gzip_helper_is_real():
    """Guard for the corrupt-file case: the stub's events file is real gzip, so the corrupt one is the only difference."""
    assert gzip.decompress(make_fetch()("x/StormEvents_details-ftp_v1.0_d2021_c20260101.csv.gz").data).startswith(b"BEGIN_YEARMONTH")
