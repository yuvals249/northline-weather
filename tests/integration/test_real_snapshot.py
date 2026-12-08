"""Winter ranking on the committed real NOAA snapshot (T021). Offline: reads data/snapshots only."""

from pathlib import Path

import pytest

from northline.config import load_config
from northline.engine.ranking import rank
from northline.snapshot import current_snapshot, open_snapshot

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = ROOT / "data" / "snapshots"


@pytest.fixture(scope="module")
def real():
    snap_id = current_snapshot(SNAPSHOTS)
    assert snap_id, "the real snapshot is committed under data/snapshots"
    return load_config(ROOT / "config"), open_snapshot(SNAPSHOTS / snap_id)


def test_snapshot_matches_config(real):
    cfg, snap = real
    assert snap.manifest["config_version"] == cfg.version, "rebuild the snapshot after changing config"


def test_winter_ranking_covers_all_twelve_hubs(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter")
    ranked = {row.hub_id for row in r.rows} | {e.hub_id for e in r.excluded_hubs}
    assert ranked == {h.id for h in cfg.hubs} and len(ranked) == 12
    for row in r.rows:
        for f in row.figures:
            assert f.coverage is not None and f.coverage.seasons_total == 30
            assert f.source.dataset


def test_midwest_is_exactly_the_four_hubs(real):
    cfg, snap = real
    r = rank(cfg, snap, "winter", region="midwest")
    assert {row.hub_id for row in r.rows} == {"chicago", "minneapolis", "kansas_city", "columbus"}


def test_hubs_below_completeness_rule_are_flagged(real):
    cfg, snap = real
    for row in rank(cfg, snap, "winter").rows:
        for f in row.figures:
            if f.status == "insufficient_data":
                assert f"insufficient_data:{f.measure_id}" in row.flags
                assert f.measure_id not in row.weights_used
            if f.coverage.seasons_used / f.coverage.seasons_total < cfg.settings.completeness.min_season_share:
                assert f.status == "insufficient_data"


def test_real_ranking_is_deterministic(real):
    cfg, snap = real
    first = rank(cfg, snap, "winter", region="midwest").model_dump_json()
    assert all(rank(cfg, snap, "winter", region="midwest").model_dump_json() == first for _ in range(5))
