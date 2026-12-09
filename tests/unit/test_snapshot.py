"""Snapshot build, atomic publish and read-only open (T006, FR-016, Principle III)."""

import sqlite3

import pytest

from northline.snapshot import SnapshotBuilder, current_snapshot, list_snapshots, open_snapshot


def test_publish_then_open_read_only(tmp_path):
    with SnapshotBuilder(tmp_path, "20260101T000000Z") as b:
        b.conn.execute("INSERT INTO stations VALUES ('S1', 'ONE', 1.0, 2.0, NULL, NULL)")
        b.publish({"data_as_of": "2025-12-31"})
    snap = open_snapshot(tmp_path / "20260101T000000Z")
    assert snap.snapshot_id == "20260101T000000Z"
    assert snap.data_as_of == "2025-12-31"
    assert snap.conn.execute("SELECT name FROM stations").fetchone()[0] == "ONE"
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        snap.conn.execute("INSERT INTO stations VALUES ('S2', 'TWO', 1.0, 2.0, NULL, NULL)")


def test_failed_build_keeps_current_snapshot(tmp_path):
    with SnapshotBuilder(tmp_path, "20260101T000000Z") as b:
        b.publish({"data_as_of": "2025-12-31"})
    with pytest.raises(RuntimeError):
        with SnapshotBuilder(tmp_path, "20260201T000000Z"):
            raise RuntimeError("source failed")
    assert list_snapshots(tmp_path) == ["20260101T000000Z"]
    assert current_snapshot(tmp_path) == "20260101T000000Z"
    assert not any(p.name.startswith(".building-") for p in tmp_path.iterdir())


def test_current_snapshot_is_latest(tmp_path):
    for sid in ("20260101T000000Z", "20260301T000000Z", "20260201T000000Z"):
        with SnapshotBuilder(tmp_path, sid) as b:
            b.publish({"data_as_of": "2025-12-31"})
    assert current_snapshot(tmp_path) == "20260301T000000Z"
    assert current_snapshot(tmp_path / "missing") is None
