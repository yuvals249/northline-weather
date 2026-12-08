"""The fixture builds as designed and the network block works (T007, SC-003)."""

import socket

import pytest

from tests.conftest import NetworkBlocked
from tests.fixtures.build_fixture import EVENTS, STATIONS


def test_fixture_snapshot_contents(snapshot, config):
    conn = snapshot.conn
    assert snapshot.data_as_of == "2026-11-30"
    assert conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0] == len(STATIONS)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == len(EVENTS)
    # echo never reports snowfall
    assert conn.execute(
        "SELECT COUNT(*) FROM daily_obs WHERE station_id = 'FX000000005' AND element = 'SNOW' AND value IS NOT NULL"
    ).fetchone()[0] == 0
    assert len(config.hubs) == 8 and config.region("midwest").hubs == ("alpha", "bravo", "charlie", "delta")


def test_external_network_is_blocked():
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("www.ncei.noaa.gov", 443), timeout=1)
    s = socket.socket()
    try:
        with pytest.raises(NetworkBlocked):
            s.connect(("93.184.216.34", 80))
    finally:
        s.close()
