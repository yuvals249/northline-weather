"""D61: nothing the user names (a hub, a region, a hazard) is ever replaced by a different valid
value. The tool schemas carry no enum for these parameters (an enum made the model send the one
valid region, Midwest, for "the South"); the descriptions list the valid values, and the server
either maps the name to the data or rejects it with the valid values, which gives the fixed
tool_rejected text (D38). The same value written differently ("Chicago", "Severe Storms") is
the same value. A NOAA Storm Events type maps to a hazard only when the data counts it in that
hazard (config `event_types`), and the answer says so in a notice. Also the prompt rules for
one-thing follow-ups (16) and no offers or questions to the user (17)."""

import re

import pytest

from northline.assistant import template
from northline.assistant.prompt import build_instructions
from northline.assistant.providers.scripted import ScriptedTurn
from northline.assistant.tools import dispatch, member_event_types, resolve_hazard, tool_schemas

T1 = {"Authorization": "Bearer token-one"}
USER_NAMED = {
    "rank_hubs": ["group", "region", "exclude_hazards"],
    "explain_ranking": ["hub_id", "other_hub_id", "group", "region", "exclude_hazards"],
    "get_hub_figures": ["hub_id"],
    "compare_hubs": ["hub_ids", "hazards"],
    "get_reported_damage": ["hub_ids"],
    "get_changes": ["hub_id"],
    "decline": ["offer_evidence", "hazards"],
}


def _has_enum(prop):
    return "enum" in prop or "enum" in prop.get("items", {})


def test_d61_no_user_named_parameter_has_an_enum_and_each_lists_its_values(config):
    schemas = {t["name"]: t["parameters"]["properties"] for t in tool_schemas(config)}
    for tool, params in USER_NAMED.items():
        for p in params:
            prop = schemas[tool][p]
            assert not _has_enum(prop), (tool, p)
            text = prop["description"]
            if "hub" in p or p == "offer_evidence":
                assert all(h.id in text for h in config.hubs), (tool, p)
            elif p == "region":
                assert all(r.id in text for r in config.regions), (tool, p)
            else:  # hazards and groups list the hazards and the event types counted in each
                assert all(h in text for h in config.hazards), (tool, p)
                assert "Tornado" in text and "Flash Flood" in text, (tool, p)
    # values the model chooses itself keep their enum
    assert _has_enum(schemas["rank_hubs"]["window"]) and _has_enum(schemas["decline"]["reason"])


def test_d61_event_types_are_members_only_where_the_data_counts_them(config):
    members = member_event_types(config)
    assert members["severe_storms"] == ["Tornado", "Hail", "Thunderstorm Wind"]
    assert members["flood"] == ["Flood", "Flash Flood", "Coastal Flood", "Storm Surge/Tide"]
    assert members["ice"] == ["Ice Storm"]
    # damage matching lists are not membership: a blizzard is not mapped to snow
    assert "Blizzard" not in sum(members.values(), [])


@pytest.mark.parametrize(
    "name, hazard",
    [("Tornado", "severe_storms"), ("tornadoes", "severe_storms"), ("hail", "severe_storms"),
     ("Flash Flood", "flood"), ("flash floods", "flood"), ("Ice Storm", "ice"),
     ("Severe Storms", "severe_storms"), ("severe_storms", "severe_storms"), ("HEAT", "heat")],
)
def test_d61_a_name_maps_to_the_data_only_by_membership_or_same_value(config, name, hazard):
    assert resolve_hazard(config, name, list(config.hazards))[0] == hazard


@pytest.mark.parametrize("name", ["earthquake", "earthquakes", "blizzard", "wildfire", "storm", "snowstorm"])
def test_d61_anything_else_is_rejected_never_guessed(config, name):
    from northline.assistant.tools import ToolInputError

    with pytest.raises(ToolInputError) as exc:
        resolve_hazard(config, name, list(config.hazards))
    assert exc.value.valid == list(config.hazards)


REJECTIONS = [
    ("rank_hubs", {"group": "winter", "region": "south"}, "unknown region 'south'", ["midwest"]),
    ("rank_hubs", {"group": "earthquake"}, "unknown ranking group 'earthquake'", None),
    ("rank_hubs", {"group": "all", "exclude_hazards": ["earthquake"]}, "unknown hazard 'earthquake'", None),
    ("explain_ranking", {"hub_id": "phoenix", "group": "all"}, "unknown hub", None),
    ("explain_ranking", {"hub_id": "alpha", "group": "all", "region": "south"}, "unknown region 'south'", ["midwest"]),
    ("get_hub_figures", {"hub_id": "phoenix", "measures": ["snow_days"]}, "unknown hub", None),
    ("compare_hubs", {"hub_ids": ["alpha", "phoenix"]}, "unknown hub", None),
    ("compare_hubs", {"hub_ids": ["alpha", "bravo"], "hazards": ["earthquake"]}, "unknown hazard 'earthquake'", None),
    ("get_reported_damage", {"hub_ids": ["phoenix"]}, "hubs ['phoenix']", None),
    ("get_changes", {"hub_id": "phoenix"}, "unknown hub", None),
    ("decline", {"reason": "investment", "offer_evidence": ["phoenix"]}, "unknown hubs", None),
    ("decline", {"reason": "forecast", "hazards": ["earthquake"]}, "unknown hazard 'earthquake'", None),
]


@pytest.mark.parametrize("tool, args, error, valid", REJECTIONS)
def test_d61_every_user_named_parameter_rejects_an_unknown_name_with_the_valid_values(config, snapshot, tool, args, error, valid):
    res = dispatch(config, snapshot, tool, args)
    assert not res.ok and res.output["is_error"] and error in res.output["error"], res.output
    assert res.output["valid"]
    if valid:
        assert res.output["valid"] == valid
    if "phoenix" in str(args) and tool != "decline":
        assert res.output["unknown_hubs"] == ["phoenix"]  # D44 wording, from state (D59)


def test_d61_the_same_value_written_differently_is_the_same_value(config, snapshot):
    res = dispatch(config, snapshot, "explain_ranking", {"hub_id": "Alpha", "group": "All", "region": "Midwest"})
    assert res.ok and (res.query["hub_id"], res.query["group"], res.query["region"]) == ("alpha", "all", "midwest")
    res = dispatch(config, snapshot, "compare_hubs", {"hub_ids": ["ALPHA", "bravo"], "hazards": ["Severe Storms"]})
    assert res.ok and res.query["hub_ids"] == ["alpha", "bravo"] and res.query["hazards"] == ["severe_storms"]
    assert res.notes == []


def test_d61_a_mapped_event_type_is_said_in_a_note(config, snapshot):
    res = dispatch(config, snapshot, "rank_hubs", {"group": "tornadoes"})
    assert res.ok and res.query["group"] == "severe_storms"
    assert res.notes == [
        "Tornado has no measure of its own: it is counted in severe storms, together with Hail and "
        "Thunderstorm Wind (days with any of these NOAA Storm Events records)."
    ]
    assert res.output["notes_shown_to_user"] == res.notes  # the model is told it is already said


def ask(client, question, conversation_id=None):
    resp = client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_d61_an_unknown_region_gets_the_fixed_rejection_and_no_table(make_ask_client):
    client, provider, _ = make_ask_client([ScriptedTurn(tool_calls=[("rank_hubs", {"group": "all", "region": "south"})]),
                                           ScriptedTurn(text="The South is not a region.")])
    a = ask(client, "what about the South?")
    assert (a["narrative_reason"], a["narrative_basis"]) == ("tool_rejected", "nothing")
    assert a["results"] == [] and a["query"] is None
    assert "unknown region 'south'" in a["narrative"] and "Valid values: midwest." in a["narrative"]


def test_d61_a_mapped_event_type_reaches_the_answer_as_a_notice(make_ask_client):
    client, _, _ = make_ask_client([ScriptedTurn(tool_calls=[("rank_hubs", {"group": "Tornado"})]),
                                    ScriptedTurn(text="Here is the severe storm ranking.")])
    a = ask(client, "just tornadoes")
    assert a["query"]["group"] == "severe_storms" and a["results"][0]["kind"] == "ranking"
    assert any(n.startswith("Tornado has no measure of its own") for n in a["notices"])
    assert a["notices"][0] in a["narrative"]  # every notice is in the narrative (D54, D59)


def test_d61_rule_13_forbids_replacing_a_named_value(config):
    text = " ".join(build_instructions(config).split())
    assert "Never replace a hub, region or hazard the user named with a different one" in text
    assert "do not call again with another value" in text


def test_rule_16_a_one_thing_follow_up_changes_only_that_thing(config):
    text = " ".join(build_instructions(config).split())
    rule = text[text.index("16. "):text.index("17. ")]
    for words in ("keeps every other parameter of previous_query", "explain_ranking for that hub",
                  "group set to that hazard", "the previous ranking with that region"):
        assert words in rule, words


OFFER = re.compile(r"if you (want|like)|would you like|shall i|let me know|want me to|ask the user|\boffer the\b", re.I)


def test_rule_17_no_prompt_rule_tool_message_or_fixed_text_offers_or_asks(config, snapshot):
    text = " ".join(build_instructions(config).split())
    assert "17. Never end an answer with an offer or a question to the user" in text
    rules = text[text.index("Rules:"):text.index("17. ")]
    assert not OFFER.search(rules), OFFER.search(rules)
    err = dispatch(config, snapshot, "rank_hubs", {"group": "x"}).output["instruction"]
    assert not OFFER.search(err) and not err.rstrip().endswith("?")
    fixed = [v for k, v in vars(template).items() if k.isupper() and isinstance(v, str)]
    fixed += [v for k, v in vars(template).items() if k.isupper() and isinstance(v, dict) for v in v.values() if isinstance(v, str)]
    assert len(fixed) > 5
    for t in fixed:
        assert not OFFER.search(t) and not t.rstrip().endswith("?"), t
