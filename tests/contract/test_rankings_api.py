"""Ranking API contract (T014, contracts/api.md, SC-001, FR-028, FR-030)."""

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
    assert {e["hub_id"] for e in entries} == {"alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf"}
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
    assert len(meta["hubs"]) == 7
    alpha = meta["hubs"][0]
    assert (alpha["station_county"], alpha["county_name"]) == ("Alpha West County, IL", "Alpha County, IL")
    assert meta["regions"][0]["hubs"] == ["alpha", "bravo", "charlie", "delta"]
    assert meta["windows"]["in_progress_winter_excluded"] == "2026-27"
    assert all(m["source"] for m in meta["measures"])
    assert meta["snapshot"]["data_as_of"] == "2026-11-30"
