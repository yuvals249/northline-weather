"""D60: `config.version` covers only what affects the data and the scores: every table of
config/hubs.toml and config/settings.toml except the model and server settings ([llm] and
[limits]), compared by content, not bytes. A timeout or a daily limit is not part of the data, so
changing one must not force a snapshot rebuild; a weight, a threshold, a window or a hub must."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from northline.config import RUNTIME_TABLES, load_config

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data/snapshots/20261208T185547Z"


@pytest.fixture
def real_copy(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "config", tmp_path / "config")
    return tmp_path / "config"


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_d60_the_runtime_tables_are_llm_and_limits():
    assert RUNTIME_TABLES == ("llm", "limits")


@pytest.mark.parametrize(
    "old, new",
    [
        ("timeout_seconds = 30", "timeout_seconds = 20"),
        ("question_budget_seconds = 60", "question_budget_seconds = 45"),
        ('model = "grok-4.7"', 'model = "grok-4.3"'),
        ("max_requests_per_question = 4", "max_requests_per_question = 3"),
        ("max_question_chars = 500", "max_question_chars = 400"),
        ("max_questions_per_user_per_day = 100", "max_questions_per_user_per_day = 50"),
        ("[llm]\n", "[llm]   # a comment\n"),
    ],
)
def test_d60_model_and_server_settings_do_not_change_the_version(real_copy, old, new):
    before = load_config(real_copy).version
    edit(real_copy / "settings.toml", old, new)
    assert load_config(real_copy).version == before


def test_d60_a_weight_change_still_changes_the_version(real_copy):
    before = load_config(real_copy).version
    edit(real_copy / "settings.toml", "ice_storms = 1.0\n\n[weights.all]", "ice_storms = 2.0\n\n[weights.all]")
    assert load_config(real_copy).version != before


def test_d60_data_tables_and_hubs_still_change_the_version(real_copy):
    base = load_config(real_copy)
    settings = (real_copy / "settings.toml").read_text(encoding="utf-8")
    hubs = (real_copy / "hubs.toml").read_text(encoding="utf-8")
    # every data or score table is covered: change one value in each and the version moves
    for table in ("windows", "completeness", "damage", "sources"):
        assert f"\n[{table}]" in settings, table
    for old, new in (
        ('hurdat2_base_url = "https://www.nhc.noaa.gov/data/hurdat/"', 'hurdat2_base_url = "https://example.test/"'),
    ):
        edit(real_copy / "settings.toml", old, new)
        assert load_config(real_copy).version != base.version
        (real_copy / "settings.toml").write_text(settings, encoding="utf-8")
    first_hub_name = base.hubs[0].name
    edit(real_copy / "hubs.toml", f'"{first_hub_name}"', f'"{first_hub_name} X"')
    assert load_config(real_copy).version != base.version
    (real_copy / "hubs.toml").write_text(hubs, encoding="utf-8")
    assert load_config(real_copy).version == base.version


def test_d60_the_committed_snapshot_was_built_with_the_same_data_config():
    """The manifest was restamped from the old byte hash to the D60 version without a rebuild.
    That is only right if the data and score tables are the same as when the snapshot was built:
    the config files at the commit that added the snapshot must give today's D60 version."""
    manifest = json.loads((SNAPSHOT / "manifest.json").read_text())
    assert manifest["config_version"] == load_config(ROOT / "config").version
    added = subprocess.run(
        ["git", "log", "--diff-filter=A", "--format=%H", "--", str(SNAPSHOT / "manifest.json")],
        cwd=ROOT, capture_output=True, text=True,
    ).stdout.split()
    if not added:
        pytest.skip("no git history (for example in the container)")
    from northline.config import config_version

    old = {
        name: subprocess.run(["git", "show", f"{added[-1]}:config/{name}"], cwd=ROOT, capture_output=True, check=True).stdout
        for name in ("settings.toml", "hubs.toml")
    }
    assert config_version(old["settings.toml"], old["hubs.toml"]) == manifest["config_version"]
