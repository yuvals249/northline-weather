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
    assert "Alpha: station FX000000001 ALPHA TEST AP (Alpha West County, IL); events: Alpha County, IL" in out
    assert "station outside the event county (D16)" in out


def test_rank_lists_not_ranked_hubs_with_reason(snapshots_root, capsys):
    assert main(["--config", str(CONFIG_DIR), "--snapshots", str(snapshots_root), "rank", "winter"]) == 0
    out = capsys.readouterr().out
    line = next(line for line in out.splitlines() if line.strip().startswith("Echo"))
    assert "insufficient" in line and "not ranked - insufficient snowfall data: 0 of 5 winters" in line
    assert " 0.00 (0/5)" not in line  # a blank is never printed as 0
    assert "Echo: station FX000000005" in out  # location shown for not-ranked hubs too


def test_rank_unknown_region(snapshots_root, capsys):
    assert main(["--config", str(CONFIG_DIR), "--snapshots", str(snapshots_root), "rank", "winter", "--region", "x"]) == 2
    assert "valid: midwest" in capsys.readouterr().err
