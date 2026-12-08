"""Per hub, measure and season counts with coverage (T012, FR-008, FR-017-FR-019, FR-035, D14).

Expected values come from the fixture design (tests/fixtures/build_fixture.py EXPECTED), not
from the engine.
"""

import pytest

from northline.engine.measures import figure
from northline.engine.seasons import history_winters, in_progress_winter
from tests.fixtures.build_fixture import EXPECTED


@pytest.mark.parametrize("hub,expected", sorted(EXPECTED["snow_days_avg"].items()))
def test_snow_day_averages(config, snapshot, hub, expected):
    f = figure(config, snapshot, hub, "snow_days")
    assert f.status == "ok"
    assert f.value == pytest.approx(expected)


@pytest.mark.parametrize("hub,expected", sorted(EXPECTED["cold_days_avg"].items()))
def test_cold_day_averages(config, snapshot, hub, expected):
    assert figure(config, snapshot, hub, "cold_days").value == pytest.approx(expected)


def test_measurable_snow_reported_alongside(config, snapshot):
    assert figure(config, snapshot, "alpha", "snow_days_measurable").value == pytest.approx(EXPECTED["measurable_avg"]["alpha"])


def test_season_below_completeness_rule_is_not_counted(config, snapshot):
    f = figure(config, snapshot, "alpha", "snow_days")
    by_season = {s.season: s for s in f.seasons}
    gap = by_season["2023-24"]
    assert gap.counted is False and gap.value is None
    assert gap.valid_days == 132 and gap.expected_days == 152
    assert gap.valid_days / gap.expected_days < config.settings.completeness.min_day_share_per_season
    assert f.coverage.seasons_used == EXPECTED["snow_days_seasons_used"]["alpha"] == 4
    assert f.coverage.seasons_total == 5


def test_null_is_never_counted_and_hub_flagged_insufficient(config, snapshot):
    f = figure(config, snapshot, "echo", "snow_days")
    assert f.status == "insufficient_data"
    assert f.value is None
    assert f.coverage.valid_days == 0 and f.coverage.share == 0.0
    assert all(s.value is None for s in f.seasons)


def test_insufficient_when_too_few_seasons_count(config, snapshot):
    """min_season_share: 4 of 5 seasons is enough at 0.80; raising it to 0.85 is not."""
    stricter = config.model_copy(
        update={
            "settings": config.settings.model_copy(
                update={"completeness": config.settings.completeness.model_copy(update={"min_season_share": 0.85})}
            )
        }
    )
    assert figure(stricter, snapshot, "alpha", "snow_days").status == "insufficient_data"
    assert figure(stricter, snapshot, "bravo", "snow_days").status == "ok"


def test_in_progress_season_is_never_used(config, snapshot):
    current = in_progress_winter(config).label
    assert current == "2026-27"
    f = figure(config, snapshot, "alpha", "snow_days")
    assert current not in {s.season for s in f.seasons}
    assert [s.label for s in history_winters(config)] == ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26"]


def test_ice_storms_count_event_days_not_records(config, snapshot):
    f = figure(config, snapshot, "alpha", "ice_storms")
    assert f.unit == "event days"
    assert f.value == pytest.approx(EXPECTED["ice_storm_days_avg"]["alpha"])  # 2 event days / 4 seasons
    assert f.source.record_ids == EXPECTED["ice_storm_record_ids"]["alpha"]  # both zone records listed
    by_season = {s.season: s.value for s in f.seasons}
    assert by_season["2022-23"] == 1  # one storm in two zones on one day counts once


@pytest.mark.parametrize("hub", EXPECTED["no_ice_events"])
def test_no_events_recorded_is_not_a_measured_zero(config, snapshot, hub):
    f = figure(config, snapshot, hub, "ice_storms")
    assert f.status == "no_events_recorded"
    assert f.source.record_ids == []


def test_event_coverage_counts_loaded_years(config, snapshot):
    f = figure(config, snapshot, "bravo", "ice_storms")
    # winters 2021-22 to 2025-26 touch 2021-2026; 2021 was not loaded
    assert f.coverage.years_expected == 6 and f.coverage.years_loaded == 5
    assert f.coverage.share == pytest.approx(5 / 6, abs=1e-4)
    assert f.coverage.seasons_used == 4  # 2021-22 does not count
    assert f.coverage.note


def test_recent_period_flag(config, snapshot):
    # last winter ends 2026-03-31, 8 months before the snapshot date: not flagged at 6 months
    assert "recent_period_incomplete" not in figure(config, snapshot, "alpha", "ice_storms").flags
    longer = config.model_copy(
        update={
            "settings": config.settings.model_copy(
                update={"completeness": config.settings.completeness.model_copy(update={"event_lag_months": 9})}
            )
        }
    )
    assert "recent_period_incomplete" in figure(longer, snapshot, "alpha", "ice_storms").flags


def test_every_figure_carries_provenance(config, snapshot):
    for hub in ("alpha", "echo"):
        for mid in ("snow_days", "cold_days", "ice_storms"):
            f = figure(config, snapshot, hub, mid)
            assert f.source.dataset
            assert f.snapshot_id == snapshot.snapshot_id
            assert f.data_as_of == "2026-11-30"
            assert f.config_version == config.version
            assert f.definition.source


def test_not_applicable_comes_only_from_config(config, snapshot):
    assert "hurricane" in config.hub("alpha").hazards_not_applicable
    assert "hurricane" not in config.hub("golf").hazards_not_applicable
