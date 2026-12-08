"""Config loading and validation (T005, FR-022, FR-023, SC-008)."""

import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from northline.config import load_config

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture
def config_copy(tmp_path: Path) -> Path:
    target = tmp_path / "config"
    shutil.copytree(REPO_CONFIG, target)
    return target


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{old!r} not found in {path.name}"
    path.write_text(text.replace(old, new, 1))


def test_real_config_loads():
    cfg = load_config(REPO_CONFIG)
    assert len(cfg.hubs) == 12
    assert {h.id for h in cfg.hubs} >= {"chicago", "atlanta", "columbus"}
    assert cfg.region("midwest").hubs == ("chicago", "minneapolis", "kansas_city", "columbus")
    assert set(cfg.settings.weights["winter"]) == {"snow_days", "cold_days", "ice_storms"}
    for m in cfg.measures:
        assert m.source and m.unit  # FR-023: every threshold has a source and a unit


def test_hurricanes_apply_only_to_miami_and_houston():
    cfg = load_config(REPO_CONFIG)
    applicable = {h.id for h in cfg.hubs if "hurricane" not in h.hazards_not_applicable}
    assert applicable == {"miami", "houston"}


def test_version_is_stable_and_changes_with_content(config_copy: Path):
    v1 = load_config(config_copy).version
    assert v1 == load_config(config_copy).version
    assert len(v1) == 12
    _replace(config_copy / "settings.toml", "max_question_chars = 500", "max_question_chars = 400")
    assert load_config(config_copy).version != v1


def test_negative_weight_is_rejected(config_copy: Path):
    _replace(config_copy / "settings.toml", "[weights.winter]                    # our decision D5: equal weights\nsnow_days = 1.0",
             "[weights.winter]                    # our decision D5: equal weights\nsnow_days = -1.0")
    with pytest.raises(ValidationError, match="negative"):
        load_config(config_copy)


def test_weight_for_unknown_measure_is_rejected(config_copy: Path):
    _replace(config_copy / "settings.toml", "ice_storms = 1.0\n\n[weights.all]", "ice_storm = 1.0\n\n[weights.all]")
    with pytest.raises(ValidationError, match="unknown measure"):
        load_config(config_copy)


def test_all_zero_weights_are_rejected(config_copy: Path):
    p = config_copy / "settings.toml"
    text = p.read_text()
    start = text.index("[weights.winter]")
    end = text.index("[weights.all]")
    block = text[start:end].replace("= 1.0", "= 0.0")
    p.write_text(text[:start] + block + text[end:])
    with pytest.raises(ValidationError, match="all zero"):
        load_config(config_copy)


def test_unknown_hazard_in_not_applicable_is_rejected(config_copy: Path):
    _replace(config_copy / "hubs.toml", 'hazards_not_applicable = ["hurricane"]', 'hazards_not_applicable = ["volcano"]')
    with pytest.raises(ValidationError, match="unknown hazards"):
        load_config(config_copy)


def test_empty_region_is_rejected(config_copy: Path):
    _replace(config_copy / "hubs.toml", 'hubs = ["chicago", "minneapolis", "kansas_city", "columbus"]', "hubs = []")
    with pytest.raises(ValidationError, match="no hubs"):
        load_config(config_copy)


def test_region_with_unknown_hub_is_rejected(config_copy: Path):
    _replace(config_copy / "hubs.toml", '"columbus"]', '"columbus", "toledo"]')
    with pytest.raises(ValidationError, match="unknown hubs"):
        load_config(config_copy)


def test_bad_state_is_rejected(config_copy: Path):
    _replace(config_copy / "hubs.toml", 'state = "IL"', 'state = "Illinois"')
    with pytest.raises(ValidationError, match="postal code"):
        load_config(config_copy)


def test_damage_settings_must_name_known_measures(config_copy: Path):
    _replace(config_copy / "settings.toml", 'measures = ["snow_days", "cold_days"', 'measures = ["snowfall", "cold_days"')
    with pytest.raises(ValidationError, match="unknown measure"):
        load_config(config_copy)


def test_negative_match_window_is_rejected(config_copy: Path):
    _replace(config_copy / "settings.toml", "match_days_before = 1", "match_days_before = -1")
    with pytest.raises(ValidationError):
        load_config(config_copy)


def test_thirteenth_hub_needs_no_code_change(config_copy: Path):
    """SC-008: adding a hub is a configuration change only."""
    with (config_copy / "hubs.toml").open("a") as f:
        f.write(
            '\n[[hubs]]\nid = "detroit"\nname = "Detroit"\nstate = "MI"\nlat = 42.2314\nlon = -83.3308\n'
            'station_id = "USW00094847"\nstation_name = "DETROIT METRO AP"\n'
            'station_county_fips = "26163"\nstation_county_name = "Wayne County, MI"\n'
            'county_fips = "26163"\ncounty_name = "Wayne County, MI"\n'
            'zones = ["WAYNE"]\nhazards_not_applicable = ["hurricane"]\n'
        )
    cfg = load_config(config_copy)
    assert len(cfg.hubs) == 13
    assert cfg.hub("detroit").name == "Detroit"


def test_d17_alternative_stations_are_used(config_copy: Path):
    cfg = load_config(config_copy)
    assert {h.id: h.active_station_id for h in cfg.hubs if h.use_alternative_station} == {
        "denver": "USW00023062", "memphis": "USC00405956", "los_angeles": "USC00049152",
    }
    assert cfg.hub("denver").active_station_county_name == "Denver County, CO"
    outside = {h.id for h in cfg.hubs if h.active_station_county_fips != h.county_fips}
    assert outside == {"chicago", "kansas_city", "atlanta"}  # D16: shown in every answer


def test_alternative_station_needs_its_county(config_copy: Path):
    _replace(config_copy / "hubs.toml", 'alternative_station_county_name = "Denver County, CO"\n', "")
    with pytest.raises(ValidationError, match="alternative station needs"):
        load_config(config_copy)
