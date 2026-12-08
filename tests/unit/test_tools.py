"""LLM tools (T026, contracts/tools.md): schemas, validation, results equal to the engine."""

import json

from northline.assistant.tools import dispatch, tool_schemas
from northline.engine.ranking import rank


def test_schemas_are_closed_and_use_config_enums(config):
    schemas = {t["name"]: t for t in tool_schemas(config)}
    assert set(schemas) == {"list_hubs_and_regions", "rank_hubs", "explain_ranking", "decline"}
    for t in schemas.values():
        assert t["parameters"]["additionalProperties"] is False
    props = schemas["rank_hubs"]["parameters"]["properties"]
    assert props["region"]["enum"] == [r.id for r in config.regions]
    assert props["exclude_hazards"]["items"]["enum"] == list(config.hazards)
    assert props["group"]["enum"] == ["winter"]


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
    (echo,) = view["not_ranked"]
    assert echo["hub_id"] == "echo" and "insufficient" in echo["reason"]
    assert echo["figures"]["snow_days"]["value"] == "insufficient data"  # a word, never 0


def test_invalid_inputs_list_valid_values(config, snapshot):
    cases = [
        ({"group": "winter", "region": "northeast"}, ["midwest"]),
        ({"group": "summer"}, ["winter"]),
        ({"group": "winter", "exclude_hazards": ["tornado"]}, list(config.hazards)),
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
    assert dispatch(config, snapshot, "drop_table", {}).output["valid"] == ["list_hubs_and_regions", "rank_hubs", "explain_ranking", "decline"]


def test_decline_and_list(config, snapshot):
    res = dispatch(config, snapshot, "decline", {"reason": "investment", "offer_evidence": ["alpha"]})
    assert res.refusal_reason == "investment" and res.evidence_hubs == ["alpha"]
    assert not dispatch(config, snapshot, "decline", {"reason": "bored"}).ok
    meta = dispatch(config, snapshot, "list_hubs_and_regions", {}).output
    assert {h["id"] for h in meta["hubs"]} >= {"alpha", "echo"} and meta["ranking_groups"] == ["winter"]


def test_explain_ranking_equals_the_engine_and_validates(config, snapshot):
    from northline.engine.explain import explain

    schema = next(t for t in tool_schemas(config) if t["name"] == "explain_ranking")["parameters"]
    assert schema["required"] == ["hub_id"]
    assert schema["properties"]["hub_id"]["enum"] == [h.id for h in config.hubs]
    assert schema["properties"]["region"]["enum"] == [r.id for r in config.regions]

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
