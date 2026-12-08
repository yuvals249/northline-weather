"""Shared test fixtures: fixture config, fixture snapshot, API client, a network block and a
clean environment.

The network block (autouse) makes any connection to a non-local address fail loudly, so the
offline suite proves the system answers with every external source unreachable (SC-003). The
clean environment (autouse) removes every variable in `northline.env.VARIABLES` and any other
NORTHLINE_* name, so a developer's shell or `--env-file` never changes a test (D48).
"""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from northline.config import load_config
from northline.env import VARIABLES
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


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    import os

    for name in {v.name for v in VARIABLES} | {n for n in os.environ if n.startswith("NORTHLINE_")}:
        monkeypatch.delenv(name, raising=False)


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


@pytest.fixture
def make_ask_client(snapshots_root, monkeypatch, tmp_path):
    """Build an API client whose LLM is a scripted provider: make_ask_client(turns, config_dir=None).

    Returns (client, provider, audit_dir). Audit lines go to a temporary folder.
    """
    from fastapi.testclient import TestClient

    from northline.api.app import create_app
    from northline.assistant.providers.scripted import ScriptedProvider

    monkeypatch.setenv("NORTHLINE_TOKENS", "analyst1:token-one,analyst2:token-two")
    clients = []

    def make(turns, config_dir=None):
        provider = ScriptedProvider(turns)
        audit_dir = tmp_path / f"audit{len(clients)}"
        app = create_app(
            config_dir=config_dir or CONFIG_DIR, snapshots_root=snapshots_root, provider=provider, audit_dir=audit_dir
        )
        client = TestClient(app)
        clients.append(client)
        return client, provider, audit_dir

    yield make
    for c in clients:
        c.close()


@pytest.fixture
def d19_config_dir(tmp_path) -> Path:
    """The fixture config with ice marked not applicable at alpha, to show D19 in every output."""
    import shutil

    cfg_dir = tmp_path / "config_d19"
    shutil.copytree(CONFIG_DIR, cfg_dir)
    hubs = cfg_dir / "hubs.toml"
    text = hubs.read_text()
    assert text.count('hazards_not_applicable = ["hurricane"]') >= 1
    hubs.write_text(text.replace('hazards_not_applicable = ["hurricane"]', 'hazards_not_applicable = ["hurricane", "ice"]', 1))
    return cfg_dir
