"""LLM tools (T026, contracts/tools.md): schemas, validation, results equal to the engine."""

import json

from northline.assistant.tools import dispatch, tool_schemas
from northline.engine.ranking import rank


def test_schemas_are_closed_and_list_config_values(config):
    schemas = {t["name"]: t for t in tool_schemas(config)}
    assert set(schemas) == {"list_hubs_and_regions", "rank_hubs", "get_hub_figures", "compare_hubs", "explain_ranking", "get_reported_damage", "get_changes", "decline"}
    for t in schemas.values():
        assert t["parameters"]["additionalProperties"] is False
    props = schemas["rank_hubs"]["parameters"]["properties"]
    # D61: user-named values have no enum; the descriptions list the config's values
    assert "midwest (Midwest)" in props["region"]["description"]
    assert all(h in props["exclude_hazards"]["description"] for h in config.hazards)
    for g in ["winter", "all", "snow", "extreme_cold", "ice", "heat", "hurricane", "flood", "severe_storms"]:  # D26
        assert g in props["group"]["description"]


def test_rank_hubs_equals_the_engine(config, snapshot):
    res = dispatch(config, snapshot, "rank_hubs", {"group": "winter", "region": "midwest"})
    assert res.ok and res.kind == "ranking"
    assert res.result == rank(config, snapshot, "winter", "midwest").model_dump(mode="json")
    view = res.output
    assert [r["hub_id"] for r in view["ranked"]] == ["alpha", "charlie", "bravo", "delta"]
    assert view["ranked"][0]["location"]["note"]  # D16 note reaches the model
    assert view["time_windows"]["winter"] == {"label": "2021-22 to 2025-26", "seasons": 5}
    json.dumps(view)


def test_not_ranked_and_status_words_reach_the_model(config, snapshot):
    view = dispatch(config, snapshot, "rank_hubs", {"group": "winter"}).output
    echo, hotel = view["not_ranked"]
    assert echo["hub_id"] == "echo" and "insufficient" in echo["reason"]
    assert echo["figures"]["snow_days"]["value"] == "insufficient data"  # a word, never 0


def test_invalid_inputs_list_valid_values(config, snapshot):
    cases = [
        ({"group": "winter", "region": "northeast"}, ["midwest"]),
        ({"group": "summer"}, ["winter", "all", "snow", "extreme_cold", "ice", "heat", "hurricane", "flood", "severe_storms"]),
        ({"group": "winter", "exclude_hazards": ["earthquake"]}, list(config.hazards)),  # D61: tornado maps
        ({"group": "winter", "colour": "red"}, None),
        ({"group": "winter", "year": 2020}, None),
        ({"group": "winter", "window": "calendar_year", "year": 1900}, None),  # outside the configured history
        ("{bad json", None),
    ]
    for args, valid in cases:
        res = dispatch(config, snapshot, "rank_hubs", args)
        assert not res.ok and res.output["is_error"] is True, args
        if valid:
            assert res.output["valid"] == valid
    assert dispatch(config, snapshot, "drop_table", {}).output["valid"] == ["list_hubs_and_regions", "rank_hubs", "get_hub_figures", "compare_hubs", "explain_ranking", "get_reported_damage", "get_changes", "decline"]


def test_decline_and_list(config, snapshot):
    res = dispatch(config, snapshot, "decline", {"reason": "investment", "offer_evidence": ["alpha"]})
    assert res.refusal_reason == "investment" and res.evidence_hubs == ["alpha"]
    assert not dispatch(config, snapshot, "decline", {"reason": "bored"}).ok
    meta = dispatch(config, snapshot, "list_hubs_and_regions", {}).output
    assert {h["id"] for h in meta["hubs"]} >= {"alpha", "echo"} and meta["ranking_groups"] == ["winter", "all", "snow", "extreme_cold", "ice", "heat", "hurricane", "flood", "severe_storms"]


def test_explain_ranking_equals_the_engine_and_validates(config, snapshot):
    from northline.engine.explain import explain

    schema = next(t for t in tool_schemas(config) if t["name"] == "explain_ranking")["parameters"]
    assert schema["required"] == ["hub_id"]
    assert all(h.id in schema["properties"]["hub_id"]["description"] for h in config.hubs)  # D61: no enum
    assert all(r.id in schema["properties"]["region"]["description"] for r in config.regions)

    res = dispatch(config, snapshot, "explain_ranking", {"hub_id": "charlie", "other_hub_id": "bravo"})
    assert res.ok and res.kind == "explanation"
    assert res.result == explain(config, snapshot, "charlie", "bravo").model_dump(mode="json")
    view = res.output
    assert view["hub_a"]["rank"] == 2 and view["tied"] is True and "snow-day average" in view["tie_break"]
    assert view["measures"][0]["hub_a"]["figure"]["seasons_used"].endswith("of 5")
    json.dumps(view)

    echo = dispatch(config, snapshot, "explain_ranking", {"hub_id": "echo"}).output
    assert echo["hub_a"]["status"] == "not ranked" and "insufficient snowfall" in echo["hub_a"]["reason"]
    assert "rank" not in echo["hub_a"] and "contribution" not in echo["measures"][0]["hub_a"]

    bad = dispatch(config, snapshot, "explain_ranking", {"hub_id": "golf", "region": "midwest"})
    assert not bad.ok and bad.output["valid"] == ["alpha", "bravo", "charlie", "delta"]
    assert not dispatch(config, snapshot, "explain_ranking", {"hub_id": "nowhere"}).ok
    assert not dispatch(config, snapshot, "explain_ranking", {"hub_id": "alpha", "other_hub_id": "alpha"}).ok
    assert not dispatch(config, snapshot, "explain_ranking", {"other_hub_id": "alpha"}).ok


def test_get_hub_figures_equals_the_engine_and_validates(config, snapshot):
    from northline.engine.measures import available_measures, lookup

    schema = next(t for t in tool_schemas(config) if t["name"] == "get_hub_figures")["parameters"]
    assert schema["required"] == ["hub_id", "measures"]
    assert schema["properties"]["measures"]["items"]["enum"] == available_measures(config)
    assert "hurricanes" in available_measures(config)  # built since T040

    args = {"hub_id": "alpha", "measures": ["snow_days", "ice_storms"], "window": "calendar_year", "year": 2023}
    res = dispatch(config, snapshot, "get_hub_figures", args)
    assert res.ok and res.kind == "figures"
    assert res.result == lookup(config, snapshot, "alpha", ["snow_days", "ice_storms"], "calendar_year", 2023).model_dump(mode="json")
    snow, ice = res.output["figures"]
    assert snow["coverage"]["days_in_window"] == 365 and snow["window"].startswith("calendar year 2023")
    assert ice["event_records"] == 2 and "missing event report" in ice["coverage"]["note"]
    json.dumps(res.output)

    echo = dispatch(config, snapshot, "get_hub_figures", {"hub_id": "echo", "measures": ["snow_days"], "window": "last_winter"})
    assert echo.output["figures"][0]["value"] == "insufficient data"  # a word, never 0

    for bad in (
        {"hub_id": "nowhere", "measures": ["snow_days"]},
        {"hub_id": "alpha", "measures": []},
        {"hub_id": "alpha", "measures": ["rain_days"]},
        {"hub_id": "alpha", "measures": ["snow_days"], "year": 2024},
        {"hub_id": "alpha", "measures": ["snow_days"], "window": "calendar_year", "year": 1900},
        {"hub_id": "alpha"},
    ):
        res = dispatch(config, snapshot, "get_hub_figures", bad)
        assert not res.ok and res.output["is_error"], bad
