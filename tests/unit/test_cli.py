"""CLI rank output on the fixture (T020). No network."""

from northline.cli import main
from tests.fixtures.build_fixture import CONFIG_DIR


def test_rank_winter_midwest(snapshots_root, capsys):
    assert main(["--config", str(CONFIG_DIR), "--snapshots", str(snapshots_root), "rank", "winter", "--region", "midwest"]) == 0
    out = capsys.readouterr().out
    order = [line.split()[1] for line in out.splitlines() if line[:2].strip().isdigit()]
    assert order == ["Alpha", "Charlie", "Bravo", "Delta"]
    assert "tied with bravo" in out
    assert "Snapshot 20261130T000000Z, data as of 2026-11-30" in out
    assert "our assumption, not WMO" in out


def test_rank_unknown_region(snapshots_root, capsys):
    assert main(["--config", str(CONFIG_DIR), "--snapshots", str(snapshots_root), "rank", "winter", "--region", "x"]) == 2
    assert "valid: midwest" in capsys.readouterr().err
