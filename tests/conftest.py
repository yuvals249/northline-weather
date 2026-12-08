"""Shared test fixtures: fixture config, fixture snapshot, API client, and a network block.

The network block (autouse) makes any connection to a non-local address fail loudly, so the
offline suite proves the system answers with every external source unreachable (SC-003).
"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from northline.config import load_config
from northline.snapshot import open_snapshot
from tests.fixtures.build_fixture import CONFIG_DIR, build_fixture

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}
_real_connect = socket.socket.connect
_real_create_connection = socket.create_connection


class NetworkBlocked(RuntimeError):
    pass


def _host_of(address) -> str | None:
    if isinstance(address, tuple) and address:
        return str(address[0])
    return None  # AF_UNIX paths and similar are local


def _guarded_connect(self, address):
    host = _host_of(address)
    if host is not None and host not in _LOCAL_HOSTS:
        raise NetworkBlocked(f"network access attempted during tests: {address!r}")
    return _real_connect(self, address)


def _guarded_create_connection(address, *args, **kwargs):
    host = _host_of(address)
    if host is not None and host not in _LOCAL_HOSTS:
        raise NetworkBlocked(f"network access attempted during tests: {address!r}")
    return _real_create_connection(address, *args, **kwargs)


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)


@pytest.fixture(scope="session")
def snapshots_root(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("snapshots")
    build_fixture(root)
    return root


@pytest.fixture(scope="session")
def config():
    return load_config(CONFIG_DIR)


@pytest.fixture(scope="session")
def snapshot(snapshots_root):
    from tests.fixtures.build_fixture import SNAPSHOT_ID

    return open_snapshot(snapshots_root / SNAPSHOT_ID)


@pytest.fixture
def api_client(config, snapshots_root, monkeypatch):
    """FastAPI test client on the fixture config and snapshot, with two demo users."""
    from fastapi.testclient import TestClient

    from northline.api.app import create_app

    monkeypatch.setenv("NORTHLINE_TOKENS", "analyst1:token-one,analyst2:token-two")
    app = create_app(config_dir=CONFIG_DIR, snapshots_root=snapshots_root)
    with TestClient(app) as client:
        yield client
