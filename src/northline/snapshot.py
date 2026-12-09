"""Versioned, immutable data snapshots (SQLite file plus manifest.json).

A snapshot is built in a temporary directory and published by an atomic rename, so a failed
build never replaces a ready snapshot (FR-016). At question time snapshots are opened read-only
(`mode=ro`); nothing here touches the network (Principle III).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DB_NAME = "weather.sqlite"
MANIFEST_NAME = "manifest.json"
BUILDING_PREFIX = ".building-"

SCHEMA = """
CREATE TABLE stations (
    station_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    lat REAL,
    lon REAL,
    first_date TEXT,
    last_date TEXT
);

-- One row per station, calendar day and element in the window, including days with no
-- report (value NULL), so coverage is a simple count. value is in US units (inches, whole F).
CREATE TABLE daily_obs (
    station_id TEXT NOT NULL,
    date TEXT NOT NULL,
    element TEXT NOT NULL CHECK (element IN ('SNOW', 'TMIN', 'TMAX')),
    value REAL,
    raw_value INTEGER,
    qflag TEXT,
    mflag TEXT,
    PRIMARY KEY (station_id, date, element)
);

-- NOAA Storm Events records matched to a hub by their own CZ_TYPE. Narrative columns are
-- never stored. Damage is NULL when blank or unparseable ("not reported"), never 0.
CREATE TABLE events (
    event_id INTEGER NOT NULL,
    hub_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    begin_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    state TEXT NOT NULL,
    cz_type TEXT NOT NULL CHECK (cz_type IN ('C', 'Z')),
    cz_fips TEXT NOT NULL,
    cz_name TEXT NOT NULL,
    source_file TEXT NOT NULL,
    damage_property_usd REAL,
    damage_crops_usd REAL,
    PRIMARY KEY (event_id, hub_id)
);
CREATE INDEX events_hub_type ON events (hub_id, event_type, begin_date);

CREATE TABLE event_years (
    year INTEGER PRIMARY KEY,
    source_file TEXT,
    loaded INTEGER NOT NULL,
    rows_matched INTEGER NOT NULL
);

CREATE TABLE hurricane_hits (
    storm_id TEXT NOT NULL,
    storm_name TEXT NOT NULL,
    year INTEGER NOT NULL,
    hub_id TEXT NOT NULL,
    closest_nmi REAL NOT NULL,
    max_wind_kt_within_radius INTEGER NOT NULL,
    hit_time TEXT NOT NULL,
    PRIMARY KEY (storm_id, hub_id)
);

-- records of any type and area per NWS office and month, for the offices in config (D31);
-- a row with records = 0 is a month in a loaded year in which the office has no records at all
CREATE TABLE office_months (
    wfo TEXT NOT NULL,
    month TEXT NOT NULL,
    records INTEGER NOT NULL,
    PRIMARY KEY (wfo, month)
);

CREATE TABLE coverage_report (
    hub_id TEXT NOT NULL,
    measure_id TEXT NOT NULL,
    season TEXT NOT NULL,
    valid_days INTEGER NOT NULL,
    expected_days INTEGER NOT NULL,
    share REAL NOT NULL,
    PRIMARY KEY (hub_id, measure_id, season)
);
"""


def new_snapshot_id(now: datetime | None = None) -> str:
    """Snapshot IDs sort by creation time, for example 20261208T182000Z."""
    now = now or datetime.now(UTC)
    return now.strftime("%Y%m%dT%H%M%SZ")


@dataclass(frozen=True, eq=False)  # hashed by identity, so engine caches can key on it
class Snapshot:
    snapshot_id: str
    path: Path
    manifest: dict[str, Any]
    conn: sqlite3.Connection

    @property
    def data_as_of(self) -> str:
        return self.manifest["data_as_of"]


class SnapshotBuilder:
    """Builds a snapshot in a temporary directory; `publish()` renames it into place.

    Use as a context manager: if the block raises, the temporary directory is removed and no
    existing snapshot is touched.
    """

    def __init__(self, root: str | Path, snapshot_id: str | None = None):
        self.root = Path(root)
        if snapshot_id is None:
            # IDs sort by time; if two builds start in the same second, move to the next free one
            now = datetime.now(UTC)
            snapshot_id = new_snapshot_id(now)
            while (self.root / snapshot_id).exists():
                now += timedelta(seconds=1)
                snapshot_id = new_snapshot_id(now)
        self.snapshot_id = snapshot_id
        self.final_dir = self.root / self.snapshot_id
        self.tmp_dir = self.root / f"{BUILDING_PREFIX}{self.snapshot_id}"
        self.conn: sqlite3.Connection | None = None
        self.published = False

    def __enter__(self) -> "SnapshotBuilder":
        if self.final_dir.exists():
            raise FileExistsError(f"snapshot {self.snapshot_id} already exists")
        self.root.mkdir(parents=True, exist_ok=True)
        if self.tmp_dir.exists():
            shutil.rmtree(self.tmp_dir)
        self.tmp_dir.mkdir()
        self.conn = sqlite3.connect(self.tmp_dir / DB_NAME)
        self.conn.executescript(SCHEMA)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None
        if not self.published and self.tmp_dir.exists():
            shutil.rmtree(self.tmp_dir)

    def publish(self, manifest: dict[str, Any]) -> Path:
        """Write the manifest, close the database and atomically rename into place."""
        assert self.conn is not None, "builder is not open"
        self.conn.commit()
        self.conn.execute("VACUUM")
        self.conn.close()
        self.conn = None
        manifest = {"snapshot_id": self.snapshot_id, **manifest}
        (self.tmp_dir / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        os.rename(self.tmp_dir, self.final_dir)
        self.published = True
        return self.final_dir


def open_snapshot(path: str | Path) -> Snapshot:
    """Open a ready snapshot read-only."""
    path = Path(path)
    manifest = json.loads((path / MANIFEST_NAME).read_text())
    uri = f"{(path / DB_NAME).resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return Snapshot(snapshot_id=manifest["snapshot_id"], path=path, manifest=manifest, conn=conn)


def list_snapshots(root: str | Path) -> list[str]:
    """IDs of ready snapshots, oldest first."""
    root = Path(root)
    if not root.exists():
        return []
    return sorted(
        p.name
        for p in root.iterdir()
        if p.is_dir() and not p.name.startswith(".") and (p / MANIFEST_NAME).exists() and (p / DB_NAME).exists()
    )


def current_snapshot(root: str | Path) -> str | None:
    """The latest ready snapshot ID, or None if there is none."""
    ids = list_snapshots(root)
    return ids[-1] if ids else None
