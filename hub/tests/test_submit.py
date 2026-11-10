"""Forwarding a report to the member's Pinpoint, and every answer it can give."""
import json

import httpx

from conftest import ALDER_CLEAR, ALDER_COUNTY_ROAD, BIRCH_STATE_ROAD, JPEG, PNG, data_uri, submit_body


def test_201_files_and_indexes(client, fake):
    seen = {}

    def ok(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json=[{"service_request_id": "REQ-20261110-ABCDEF01",
                                          "service_notice": None, "account_id": None}])
    fake.submit["alder"] = ok
    r = client.post("/api/submit", json=submit_body(
        first_name="Ana", last_name="Diaz", email="ana@example.com", phone="555 0123",
        address="1 Main St", language="es", photos=[data_uri(JPEG)]))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["outcome"] == "filed" and body["service_request_id"] == "REQ-20261110-ABCDEF01"
    assert body["track_url"] == "https://alder.example.org/#track/REQ-20261110-ABCDEF01"
    sent = seen["body"]
    assert sent["api_key"] == "key-alder" and sent["service_code"] == "trash"
    assert sent["lat"] == ALDER_CLEAR[0] and sent["long"] == ALDER_CLEAR[1]
    assert sent["email"] == "ana@example.com" and sent["preferred_language"] == "es"
    assert sent["address_string"] == "1 Main St"
    assert sent["media_url"][0].startswith("data:image/jpeg;base64,")
    # the index row exists, and holds nothing else
    assert client.hub.index.find("REQ-20261110-ABCDEF01")[0] == "alder"
    cols = [c[1] for c in client.hub.index.conn.execute("PRAGMA table_info(request_index)")]
    assert cols == ["service_request_id", "member", "created_at"]
    # api key never returned
    assert "key-alder" not in r.text


def test_county_road_report_goes_to_county_with_answers(client, fake):
    seen = {}

    def ok(request):
        seen["host"] = request.url.host
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json=[{"service_request_id": "REQ-1-COUNTY", "service_notice": None}])
    fake.submit["lakemoor"] = ok
    r = client.post("/api/submit", json=submit_body(point=ALDER_COUNTY_ROAD, code="pothole",
                                                    target_member="lakemoor", target_service_code="POTHOLE"))
    assert r.status_code == 201, r.text
    assert seen["host"] == "lakemoor-backend" and seen["body"]["service_code"] == "POTHOLE"
    assert r.json()["reason"] == "road_owner"


def test_required_attribute_enforced(client, fake):
    r = client.post("/api/submit", json=submit_body(code="pothole"))
    assert r.status_code == 422
    assert r.json()["fields"][0]["field"] == "attribute:q1"
    r = client.post("/api/submit", json=submit_body(code="pothole", attributes={"q1": "Huge"}))
    assert r.status_code == 422
    r = client.post("/api/submit", json=submit_body(code="pothole", attributes={"q1": "Large", "q2": "abc"}))
    assert r.status_code == 422
    r = client.post("/api/submit", json=submit_body(code="pothole", attributes={"q1": "Large", "zz": "x"}))
    assert r.status_code == 422
    seen = {}

    def ok(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json=[{"service_request_id": "REQ-OK-0001"}])
    fake.submit["alder"] = ok
    r = client.post("/api/submit", json=submit_body(code="pothole", attributes={"q1": "Large", "q2": "3"}))
    assert r.status_code == 201
    assert seen["body"]["attribute"] == {"q1": "Large", "q2": "3"}


def test_route_changed_is_not_filed(client, fake):
    r = client.post("/api/submit", json=submit_body(point=ALDER_COUNTY_ROAD, code="pothole",
                                                    target_member="alder", target_service_code="pothole"))
    assert r.status_code == 409 and r.json()["outcome"] == "route_changed"
    assert not any(c[0] == "POST" for c in fake.calls)


def test_agency_road_is_never_filed(client, fake):
    r = client.post("/api/submit", json=submit_body(point=BIRCH_STATE_ROAD, member="birchfield", code="pothole"))
    assert r.status_code == 409 and r.json()["outcome"] == "agency"
    assert not any(c[0] == "POST" for c in fake.calls)


def test_409_structured_detail(client, fake):
    fake.submit["alder"] = lambda req: httpx.Response(409, json={"detail": {
        "error": "redirected", "jurisdiction": "Parks Commission", "message": "Parks handles this.",
        "contacts": [{"name": "Parks", "phone": "555-0111", "email": None, "url": "javascript:alert(1)"}],
        "road": "Lake Rd"}})
    r = client.post("/api/submit", json=submit_body())
    assert r.status_code == 409
    b = r.json()
    assert b["outcome"] == "redirected" and b["message"] == "Parks handles this."
    assert b["contacts"][0]["phone"] == "555-0111" and b["contacts"][0]["url"] is None
    assert b["road"] == "Lake Rd" and b["member"]["phone"] == "555-0101"


def test_409_georeport_list(client, fake):
    fake.submit["alder"] = lambda req: httpx.Response(409, json=[{"code": 409, "description": "Call the county."}])
    b = client.post("/api/submit", json=submit_body()).json()
    assert b["outcome"] == "redirected" and b["message"] == "Call the county." and b["contacts"] == []


def test_409_georeport_list_with_redirect(client, fake):
    fake.submit["alder"] = lambda req: httpx.Response(409, json=[{"code": 409, "description": "State road",
        "redirect": {"jurisdiction": "NJDOT", "message": "State road", "road": "Route 1",
                     "contacts": [{"name": "NJDOT", "phone": "1-800-768-4653"}]}}])
    b = client.post("/api/submit", json=submit_body()).json()
    assert b["outcome"] == "redirected" and b["jurisdiction"] == "NJDOT"
    assert b["contacts"][0]["phone"] == "1-800-768-4653" and b["road"] == "Route 1"


def test_409_garbage_body(client, fake):
    fake.submit["alder"] = lambda req: httpx.Response(409, text="<html>nope</html>")
    b = client.post("/api/submit", json=submit_body()).json()
    assert b["outcome"] == "redirected" and b["message"] is None


def test_400_messages_both_shapes(client, fake):
    fake.submit["alder"] = lambda req: httpx.Response(400, json=[{"code": 400, "description": "description too short"}])
    r = client.post("/api/submit", json=submit_body())
    assert r.status_code == 400 and r.json()["messages"] == ["description too short"]
    fake.submit["alder"] = lambda req: httpx.Response(400, json={"detail": "Invalid service code: x"})
    assert client.post("/api/submit", json=submit_body()).json()["messages"] == ["Invalid service code: x"]


def test_403_is_a_config_error(client, fake):
    fake.submit["alder"] = lambda req: httpx.Response(403, json=[{"code": 403, "description": "Invalid or revoked api_key"}])
    r = client.post("/api/submit", json=submit_body())
    assert r.status_code == 502 and r.json()["outcome"] == "error"
    assert "api_key" not in r.text


def test_timeout_is_unavailable_and_not_retried(client, fake):
    def slow(request):
        raise httpx.ReadTimeout("slow")
    fake.submit["alder"] = slow
    r = client.post("/api/submit", json=submit_body())
    assert r.status_code == 504
    b = r.json()
    assert b["outcome"] == "unavailable" and b["member"]["phone"] == "555-0101"
    assert "Alder Township's system didn't respond" in b["message"]
    assert sum(1 for c in fake.calls if c[0] == "POST") == 1
    assert client.hub.index.conn.execute("SELECT COUNT(*) FROM request_index").fetchone()[0] == 0


def test_500_is_unavailable(client, fake):
    fake.submit["alder"] = lambda req: httpx.Response(500, text="oops")
    r = client.post("/api/submit", json=submit_body())
    assert r.status_code == 504 and r.json()["outcome"] == "unavailable"
    assert sum(1 for c in fake.calls if c[0] == "POST") == 1


def test_missing_key_never_calls(client, fake):
    client.hub.pinpoint.keys["alder"] = None
    r = client.post("/api/submit", json=submit_body())
    assert r.status_code == 502
    assert not any(c[0] == "POST" for c in fake.calls)


def test_body_validation(client):
    assert client.post("/api/submit", json=submit_body(description="short")).status_code == 422
    assert client.post("/api/submit", json=submit_body(description="x" * 4001)).status_code == 422
    assert client.post("/api/submit", json=submit_body(email="not-an-email")).status_code == 422
    assert client.post("/api/submit", json=submit_body(lat=39.0)).status_code == 400
    assert client.post("/api/submit", json=submit_body(extra_field=1)).status_code == 422


def test_body_size_cap(client):
    big = "A" * (10 * 1024 * 1024 + 10)
    r = client.post("/api/submit", content=big, headers={"content-type": "application/json"})
    assert r.status_code == 413
    r = client.post("/api/route", content="x" * 70000, headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_streamed_body_over_cap_without_content_length(client, fake):
    def chunks():
        for _ in range(12):
            yield b"A" * (1024 * 1024)
    r = client.post("/api/submit", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.headers["x-content-type-options"] == "nosniff"
    assert not any(c[0] == "POST" for c in fake.calls)


def test_logs_carry_no_pii_or_keys(client, fake, caplog):
    import logging

    from app.logs import JsonFormatter
    caplog.set_level(logging.DEBUG)
    client.get("/api/geocode", params={"q": "742 Evergreen Terrace"})
    client.post("/api/submit", json=submit_body(email="secret.person@example.com", first_name="Zelda",
                                                phone="555 0199", description="Something private here."))
    fmt = JsonFormatter()
    out = "\n".join(fmt.format(r) for r in caplog.records)
    assert "report filed" in out
    for needle in ("secret.person", "Zelda", "Evergreen", "private here", "key-alder", "555 0199"):
        assert needle not in out
