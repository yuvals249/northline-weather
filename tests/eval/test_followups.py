"""Follow-up questions through `POST /v1/ask` with the scripted provider (T043, US5, FR-036, D30).

A follow-up changes only the mentioned parameter of the previous answer's main query; the answer
shows what changed and which hubs moved; a narrative claiming a change the tool input lacks is
replaced by the template; a conversation stays on its snapshot and says so if a newer one exists.
"""

import json
import shutil

import pytest

from northline.assistant.providers.scripted import ScriptedTurn
from tests.fixtures.build_fixture import CONFIG_DIR, EXPECTED, SNAPSHOT_ID

T1 = {"Authorization": "Bearer token-one"}


def ask(client, question, conversation_id=None):
    resp = client.post("/v1/ask", json={"question": question, "conversation_id": conversation_id}, headers=T1)
    assert resp.status_code == 200, resp.text
    return resp.json()


def rank_turn(**args):
    return ScriptedTurn(tool_calls=[("rank_hubs", args)])


def ranking(client, group, **params):
    return client.get(f"/v1/rankings/{group}", params=params, headers=T1).json()


def positions(r):
    out = {row["hub_id"]: row["rank"] for row in r["rows"]}
    out.update({nr["hub_id"]: None for nr in r["not_ranked"]})
    return out


def expected_changes(before, after):
    b, a = positions(before), positions(after)
    return [{"hub_id": h, "before": b.get(h), "after": a[h]} for h in after["query"]["hubs"] if b.get(h) != a[h]]


def strip_names(changes):
    return [{k: c[k] for k in ("hub_id", "before", "after")} for c in changes]


# ---------------------------------------------------------------- US5 scenario 1


def test_without_heat_after_all_hazards_equals_a_fresh_ranking(make_ask_client):
    client, _, _ = make_ask_client(
        [rank_turn(group="all"), ScriptedTurn(text=None), rank_turn(group="all", exclude_hazards=["heat"]),
         ScriptedTurn(text="Without heat, the order changes as shown.")]
    )
    first = ask(client, "Rank all hubs on all hazards")
    second = ask(client, "ok, and without heat?", first["conversation_id"])
    fresh = ranking(client, "all", exclude=["heat"])
    assert second["results"] == [{"kind": "ranking", "data": fresh}]
    assert second["changed"] == ["exclude_hazards"]
    assert {k: v for k, v in second["query"].items() if k != "exclude_hazards"} == {
        k: v for k, v in first["query"].items() if k != "exclude_hazards"
    }
    assert strip_names(second["rank_changes"]) == expected_changes(first["results"][0]["data"], fresh)
    assert second["rank_changes"], "the fixture is designed so that removing heat moves hubs"
    assert second["guard"]["followup_check"] == "passed" and first["guard"]["followup_check"] is None


def test_only_the_midwest_changes_only_the_region(make_ask_client):
    client, _, _ = make_ask_client(
        [rank_turn(group="winter"), ScriptedTurn(text=None), rank_turn(group="winter", region="midwest"), ScriptedTurn(text=None)]
    )
    first = ask(client, "Which hubs are worst in winter?")
    second = ask(client, "only the Midwest", first["conversation_id"])
    assert second["changed"] == ["region"]
    assert second["results"][0]["data"] == ranking(client, "winter", region="midwest")
    assert second["rank_changes"] == []  # another list of hubs: positions are not comparable


# ---------------------------------------------------------------- US5 scenario 2


def test_without_heat_when_heat_was_not_in_the_query(make_ask_client):
    client, _, _ = make_ask_client(
        [rank_turn(group="winter"), ScriptedTurn(text=None), rank_turn(group="winter", exclude_hazards=["heat"]), ScriptedTurn(text=None)]
    )
    first = ask(client, "Which hubs are worst in winter?")
    second = ask(client, "without heat", first["conversation_id"])
    before, after = first["results"][0]["data"], second["results"][0]["data"]
    assert after["rows"] == before["rows"] and after["not_ranked"] == before["not_ranked"]  # unchanged
    assert after["parameters_used"]["excluded_not_in_view"] == ["heat"]
    # D54: said once, in the narrative (here the template's), never again as a notice
    sentence = "Heat is not part of the winter ranking, so excluding it changes nothing."
    assert second["narrative_source"] == "template"
    assert second["notices"] == [] and second["narrative"].count(sentence) == 1
    assert second["rank_changes"] == []


def test_d54_model_text_says_it_once_and_no_notice_repeats_it(make_ask_client):
    """Demo review: the model wrote the sentence (prompt rule 6) and the server sent it again as a
    notice, which the page printed right below it. Now only the narrative says it."""
    sentence = "Heat is not part of the winter ranking, so excluding it changes nothing."
    client, _, _ = make_ask_client(
        [rank_turn(group="winter"), ScriptedTurn(text=None),
         rank_turn(group="winter", exclude_hazards=["heat"]), ScriptedTurn(text=sentence + " The order is the same.")]
    )
    first = ask(client, "Which hubs are worst in winter?")
    second = ask(client, "but without heat?", first["conversation_id"])
    assert second["narrative_source"] == "model" and second["narrative"].count(sentence) == 1
    assert second["notices"] == []


# ---------------------------------------------------------------- follow-up check


@pytest.mark.parametrize(
    "turn,text,verdict",
    [
        (rank_turn(group="all"), "Without heat, Alpha still leads with 0.4048.", "failed: says 'without heat'"),
        (rank_turn(group="all"), "Heat is removed now; Alpha leads.", "failed: says 'heat is removed'"),
        (rank_turn(group="all"), "For only the Midwest, Alpha leads.", "failed: says 'only the midwest'"),
        (rank_turn(group="all", exclude_hazards=["heat"]), "Without heat, the order changes as shown.", "passed"),
    ],
)
def test_a_claimed_change_must_be_in_the_tool_input(make_ask_client, turn, text, verdict):
    client, _, _ = make_ask_client([rank_turn(group="all"), ScriptedTurn(text=None), turn, ScriptedTurn(text=text)])
    first = ask(client, "Rank all hubs on all hazards")
    second = ask(client, "ok, and without heat?", first["conversation_id"])
    assert second["guard"]["followup_check"].startswith(verdict)
    if verdict == "passed":
        assert second["narrative_source"] == "model" and second["narrative"] == text
    else:
        assert second["narrative_source"] == "template" and second["guard"]["replaced"]
        assert second["guard"]["passed"]  # the numbers were fine; the claim was not


# ---------------------------------------------------------------- D30: the main query


def _why_turns(order):
    calls = [("explain_ranking", {"hub_id": "foxtrot", "group": g}) for g in order]
    return [ScriptedTurn(tool_calls=calls), ScriptedTurn(text=None)]


@pytest.mark.parametrize("order", [("all", "winter"), ("winter", "all")])
def test_d30_why_dallas_then_without_heat_reranks_all_hazards(make_ask_client, order):
    """Dana's flow on the fixture's Dallas-like hub: the answer is about the all-hazards ranking
    (D10), so "without heat" re-ranks all hazards without heat, whichever explanation came first."""
    turns = _why_turns(order) + [rank_turn(group="all", exclude_hazards=["heat"]), ScriptedTurn(text=None)]
    client, provider, _ = make_ask_client(turns)
    why = ask(client, "Why does Foxtrot keep showing up so high?")
    assert why["query"]["tool"] == "explain_ranking" and why["query"]["group"] == "all"
    assert [r["data"]["ranking_query"]["hazard_group"] for r in why["results"]] == ["all", "winter"]
    assert why["results"][1]["data"]["hub_a"]["rank"] == EXPECTED["foxtrot_winter_rank"]  # D10: given alongside
    follow = ask(client, "ok, and without heat?", why["conversation_id"])
    fresh = ranking(client, "all", exclude=["heat"])
    assert follow["results"] == [{"kind": "ranking", "data": fresh}]
    assert follow["changed"] == ["exclude_hazards", "hub_id", "tool"]  # group stays "all"
    # the model was told the previous main query
    instructions = provider.requests[len(_why_turns(order))]["instructions"]
    previous = json.loads(instructions.split("previous_query (the main query of the previous answer in this conversation): ")[1])
    assert previous["group"] == "all" and previous["hub_id"] == "foxtrot"
    # positions compared with the all-hazards ranking the explanation was about
    assert strip_names(follow["rank_changes"]) == expected_changes(ranking(client, "all"), fresh)


def test_d30_the_first_result_is_the_main_one(make_ask_client):
    turns = [
        ScriptedTurn(tool_calls=[("compare_hubs", {"hub_ids": ["hotel", "golf"], "hazards": ["flood"]}),
                                 ("get_hub_figures", {"hub_id": "golf", "measures": ["floods"]})]),
        ScriptedTurn(text=None),
    ]
    client, _, _ = make_ask_client(turns)
    a = ask(client, "Hotel vs Golf for flooding?")
    assert [r["kind"] for r in a["results"]] == ["comparison", "figures"] and a["query"]["tool"] == "compare_hubs"


def test_the_first_question_has_no_previous_query(make_ask_client):
    client, provider, _ = make_ask_client([rank_turn(group="winter"), ScriptedTurn(text=None)])
    a = ask(client, "Which hubs are worst in winter?")
    assert a["changed"] == [] and a["rank_changes"] == [] and a["notices"] == []
    assert "previous_query (the main query" not in provider.requests[0]["instructions"]


# ---------------------------------------------------------------- FR-036: pinned snapshot


def test_follow_ups_keep_the_snapshot_and_say_a_newer_one_exists(snapshots_root, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from northline.api.app import create_app
    from northline.assistant.providers.scripted import ScriptedProvider

    monkeypatch.setenv("NORTHLINE_TOKENS", "analyst1:token-one")
    root = tmp_path / "snapshots"
    shutil.copytree(snapshots_root / SNAPSHOT_ID, root / SNAPSHOT_ID)
    turns = [rank_turn(group="winter"), ScriptedTurn(text=None)] * 3
    app = create_app(config_dir=CONFIG_DIR, snapshots_root=root, provider=ScriptedProvider(turns), audit_dir=tmp_path / "a")
    with TestClient(app) as client:
        first = ask(client, "Which hubs are worst in winter?")
        assert first["snapshot_id"] == SNAPSHOT_ID and first["newer_snapshot_id"] is None
        # a refresh publishes a newer snapshot while the server runs
        newer = "20261201T000000Z"
        shutil.copytree(root / SNAPSHOT_ID, root / newer)
        manifest = json.loads((root / newer / "manifest.json").read_text())
        manifest["snapshot_id"] = newer
        (root / newer / "manifest.json").write_text(json.dumps(manifest))

        follow = ask(client, "same again", first["conversation_id"])
        assert follow["snapshot_id"] == SNAPSHOT_ID and follow["newer_snapshot_id"] == newer
        assert follow["notices"][-1].startswith(f"This conversation stays on snapshot {SNAPSHOT_ID}")
        assert f"a newer snapshot {newer} exists" in follow["narrative"]
        fresh = ask(client, "Which hubs are worst in winter?")  # a new conversation uses the newest
        assert fresh["snapshot_id"] == newer and fresh["newer_snapshot_id"] is None and fresh["notices"] == []
        assert client.get("/healthz").json()["snapshot_id"] == newer


def test_d56_a_lookup_after_a_ranking_keeps_the_models_honest_missing_day_text(make_ask_client):
    """Demo review, reproduced live twice: after a ranking, the Denver lookup's text said a missing
    day is 'not a day without snow' and was replaced by the template. It is a lookup: nothing
    was excluded, and the sentence is the missing-data honesty the prompt asks for."""
    text = "Charlie's snow days are below. One day is missing, so that missing day is unknown, not a day without snow."
    turns = [
        ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]),
        ScriptedTurn(text="Alpha ranks first."),
        ScriptedTurn(tool_calls=[("get_hub_figures", {"hub_id": "charlie", "measures": ["snow_days"], "window": "calendar_year"})]),
        ScriptedTurn(text=text),
    ]
    client, _, audit = make_ask_client(turns)
    first = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    second = client.post(
        "/v1/ask", json={"question": "How many snow days did Charlie have last year?", "conversation_id": first["conversation_id"]}, headers=T1
    ).json()
    assert second["guard"]["followup_check"] == "passed", second["guard"]
    assert second["narrative_source"] == "model" and second["narrative"] == text


def test_d56_audit_keeps_the_models_text_only_when_it_was_replaced(make_ask_client):
    """A replaced text is kept in the audit (model_text) so a false positive can be diagnosed;
    a text that was used is the narrative already, so it is not written twice."""
    turns = [ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha has 99 days."),
             ScriptedTurn(tool_calls=[("rank_hubs", {"group": "winter"})]), ScriptedTurn(text="Alpha ranks first.")]
    client, _, audit = make_ask_client(turns)
    replaced = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    used = client.post("/v1/ask", json={"question": "Which hubs are worst in winter?"}, headers=T1).json()
    lines = [json.loads(x) for x in next(audit.glob("*.jsonl")).read_text().splitlines()]
    assert replaced["guard"]["replaced"] and lines[0]["model_text"] == "Alpha has 99 days."
    assert not used["guard"]["replaced"] and "model_text" not in lines[1]
