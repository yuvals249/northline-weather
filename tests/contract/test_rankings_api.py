"""Ranking API contract (T014, contracts/api.md, SC-001, FR-028, FR-030)."""

import csv
import io

import pytest

from northline.api.csv_export import COLUMNS
from tests.fixtures.build_fixture import EXPECTED

T1 = {"Authorization": "Bearer token-one"}
T2 = {"Authorization": "Bearer token-two"}

RANKING_FIELDS = {
    "query", "parameters_used", "rows", "weights_used", "method", "not_ranked",
    "snapshot_id", "data_as_of", "config_version",
}
ROW_FIELDS = {
    "rank", "hub_id", "hub_name", "score", "scaled", "weights_used", "location", "figures", "flags", "tied_with",
}
LOCATION_FIELDS = {"station_id", "station_name", "station_county", "event_county"}


def test_winter_ranking_fields(api_client):
    resp = api_client.get("/v1/rankings/winter", headers=T1)
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == RANKING_FIELDS
    assert [r["hub_id"] for r in body["rows"]] == EXPECTED["winter_order"]
    for row in body["rows"]:
        assert set(row) == ROW_FIELDS
        for f in row["figures"]:
            assert f["source"]["dataset"]
            assert f["snapshot_id"] == body["snapshot_id"]
            assert f["data_as_of"] == "2026-11-30"
            assert f["config_version"] == body["config_version"]


def test_d16_station_and_county_in_every_answer(api_client):
    body = api_client.get("/v1/rankings/winter", headers=T1).json()
    entries = body["rows"] + body["not_ranked"]
    assert {e["hub_id"] for e in entries} == {"alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"}
    for e in entries:
        assert all(e["location"][k] for k in LOCATION_FIELDS)
        for f in e["figures"]:
            assert f["location"] == e["location"]
    alpha = next(e for e in entries if e["hub_id"] == "alpha")
    assert alpha["location"]["station_county"] == "Alpha West County, IL"
    assert alpha["location"]["event_county"] == "Alpha County, IL"
    assert "D16" in alpha["location"]["note"]
    bravo = next(e for e in entries if e["hub_id"] == "bravo")
    assert bravo["location"]["note"] is None


def test_d18_not_ranked_hub_is_listed_with_reason(api_client):
    body = api_client.get("/v1/rankings/winter", headers=T1).json()
    assert [r["hub_id"] for r in body["not_ranked"]] == EXPECTED["winter_not_ranked"]
    assert "insufficient snowfall data" in body["not_ranked"][0]["reason"]
    without_snow = api_client.get("/v1/rankings/winter", params={"exclude": "snow"}, headers=T1).json()
    assert without_snow["not_ranked"] == []
    assert [r["hub_id"] for r in without_snow["rows"]] == EXPECTED["winter_without_snow_order"]


def test_midwest_region(api_client):
    body = api_client.get("/v1/rankings/winter", params={"region": "midwest"}, headers=T1).json()
    assert [r["hub_id"] for r in body["rows"]] == EXPECTED["midwest_order"]
    assert body["query"]["region"] == "midwest"


def test_sign_in_required(api_client):
    assert api_client.get("/v1/rankings/winter").status_code == 401
    assert api_client.get("/v1/rankings/winter", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert api_client.get("/v1/meta").status_code == 401


@pytest.mark.parametrize("token", [b"caf\xe9", b"token-one\xa0", "caf\u00e9".encode()])
def test_a_non_ascii_token_gets_the_json_401_never_a_500(api_client, token):
    """T063: hmac.compare_digest raised on non-ASCII text, so such a header got a plain-text 500,
    which the analyst page read as "server could not be reached"."""
    for path in ("/v1/meta", "/v1/rankings/winter.csv"):
        resp = api_client.get(path, headers={"Authorization": b"Bearer " + token})
        assert resp.status_code == 401
        assert resp.headers["content-type"] == "application/json"
        assert resp.json() == {"error": "sign in with a valid bearer token"}
    resp = api_client.post("/v1/ask", json={"question": "x"}, headers={"Authorization": b"Bearer " + token})
    assert resp.status_code == 401 and resp.json()["error"] == "sign in with a valid bearer token"


def test_unknown_region_and_group_list_valid_values(api_client):
    resp = api_client.get("/v1/rankings/winter", params={"region": "northeast"}, headers=T1)
    assert resp.status_code == 404
    assert resp.json()["valid"] == ["midwest"]
    resp = api_client.get("/v1/rankings/spring", headers=T1)
    assert resp.status_code == 404
    assert "winter" in resp.json()["valid"]


def test_unknown_window_is_rejected(api_client):
    resp = api_client.get("/v1/rankings/winter", params={"window": "decade"}, headers=T1)
    assert resp.status_code == 400
    assert "history" in resp.json()["valid"]


def test_twenty_calls_two_users_byte_identical(api_client):
    """SC-001: the same ranking requested 20 times by two users is identical."""
    first = api_client.get("/v1/rankings/winter", params={"region": "midwest"}, headers=T1).content
    for i in range(20):
        headers = T1 if i % 2 else T2
        assert api_client.get("/v1/rankings/winter", params={"region": "midwest"}, headers=headers).content == first


def test_healthz_and_meta(api_client, config):
    h = api_client.get("/healthz")
    assert h.status_code == 200 and h.json()["config_version"] == config.version
    meta = api_client.get("/v1/meta", headers=T1).json()
    assert len(meta["hubs"]) == 8
    alpha = meta["hubs"][0]
    assert (alpha["station_county"], alpha["county_name"]) == ("Alpha West County, IL", "Alpha County, IL")
    assert meta["regions"][0]["hubs"] == ["alpha", "bravo", "charlie", "delta"]
    assert meta["windows"]["in_progress_winter_excluded"] == "2026-27"
    assert all(m["source"] for m in meta["measures"])
    assert meta["snapshot"]["data_as_of"] == "2026-11-30"


# ------------------------------------------------------------ CSV export (T032, FR-034)


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_csv_has_every_hub_and_measure_with_location_and_status(make_ask_client, d19_config_dir):
    client, _, _ = make_ask_client([], config_dir=d19_config_dir)
    resp = client.get("/v1/rankings/winter.csv", headers=T1)
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    rows = _rows(resp.text)
    assert list(rows[0]) == COLUMNS
    body = client.get("/v1/rankings/winter", headers=T1).json()
    n_measures = len(body["parameters_used"]["measures"])
    assert len(rows) == 8 * n_measures  # one row per hub and measure, ranked and not ranked

    # D16: station, station county and event county on every row; the note where they differ
    for r in rows:
        assert r["station_id"] and r["station_county"] and r["event_county"]
        assert r["snapshot_id"] == body["snapshot_id"] and r["config_version"] == body["config_version"]
    alpha = [r for r in rows if r["hub_id"] == "alpha"]
    assert all(r["location_note"] for r in alpha) and alpha[0]["station_county"] != alpha[0]["event_county"]

    # D18: echo is listed as not ranked, with the reason, and its missing figure is a word, not 0
    echo = [r for r in rows if r["hub_id"] == "echo"]
    assert {r["rank"] for r in echo} == {"not ranked"} and all("insufficient" in r["not_ranked_reason"] for r in echo)
    snow = next(r for r in echo if r["measure_id"] == "snow_days")
    assert snow["status"] == "insufficient data" and snow["value"] == "" and snow["score"] == ""

    # D19: alpha's ice is not applicable: empty value, the words in status and scaled, weight kept
    ice = next(r for r in alpha if r["measure_id"] == "ice_storms")
    assert ice["status"] == "not applicable" and ice["value"] == "" and ice["scaled"] == "not applicable"
    assert float(ice["weight"]) > 0

    ranked_ids = [r["hub_id"] for r in rows if r["rank"] != "not ranked"]
    assert list(dict.fromkeys(ranked_ids)) == [r["hub_id"] for r in body["rows"]]


def test_csv_follows_the_query_and_is_repeatable(make_ask_client):
    client, _, _ = make_ask_client([])
    url = "/v1/rankings/winter.csv?region=midwest"
    a, b = client.get(url, headers=T1), client.get(url, headers=T1)
    assert a.text == b.text
    hubs = list(dict.fromkeys(r["hub_id"] for r in _rows(a.text)))
    assert hubs == EXPECTED["midwest_order"]
    assert {r["region"] for r in _rows(a.text)} == {"midwest"}
    no_snow = _rows(client.get("/v1/rankings/winter.csv?exclude=snow", headers=T1).text)
    assert "not ranked" not in {r["rank"] for r in no_snow}  # D18: without snow, echo is ranked
    assert client.get("/v1/rankings/winter.csv").status_code == 401
    assert client.get("/v1/rankings/winter.csv?region=nowhere", headers=T1).status_code == 404
