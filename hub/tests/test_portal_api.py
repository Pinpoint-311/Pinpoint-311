"""The resident portal's own /api calls, answered by the hub for the towns.

The page is the normal Pinpoint portal bundle with location_first on; these
check the hub answers in the shapes that bundle reads (frontend/src/types and
services/api.ts), using answers copied from real towns (tests/fixtures).
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from conftest import (ALDER_CLEAR, ALDER_COUNTY_ROAD, BIRCH_STATE_ROAD, CEDAR_CLEAR, CEDAR_COUNTY_ROAD,
                      JPEG, OUTSIDE_TOWNS, data_uri, fixture)

SUBMIT = "/api/open311/v2/portal/requests"
COUNTY_ROAD_CODES = ["POTHOLE", "SIGNAL", "SIGN", "BRIDGE", "DRAIN", "SNOW", "GUARDRAIL", "OTHER"]
BROWSER = {"Cookie": "session=abc; pp_token=xyz", "Authorization": "Bearer staff-token",
           "X-Api-Key": "browser-key", "X-Forwarded-For": "6.6.6.6"}

# frontend/src/types/index.ts ServiceDefinition (required fields)
SERVICE_KEYS = {"id", "service_code", "service_name", "description", "icon", "is_active", "display_order",
                "departments", "routing_mode", "routing_config", "location_mode", "hidden_from_public"}
# frontend/src/types/index.ts SystemSettings (required fields) + the new flag
SETTINGS_KEYS = {"id", "township_name", "logo_url", "favicon_url", "hero_text", "primary_color", "modules",
                 "updated_at", "location_first"}
# services/api.ts roadCheck()
ROAD_CHECK_KEYS = {"blocked", "block_type", "jurisdiction", "message", "message_is_default", "contacts",
                   "road", "detected_road"}


@pytest.fixture
def portal(cfg, fake, tmp_path, web_dir):
    """The example county with the real county's road categories."""
    cfg.members["lakemoor"].road_categories = list(COUNTY_ROAD_CODES)
    cfg.members["lakemoor"].aliases = ["County of Lakemoor"]
    for mid in ("alder", "birchfield", "dunmore"):
        cfg.members[mid].road_categories = ["POTHOLE", "SNOW"]
    keys = {mid: f"key-{mid}" for mid in cfg.members}
    app = create_app(cfg, keys=keys, db_path=str(tmp_path / "hub.sqlite3"),
                     transport=httpx.MockTransport(fake.handler), web_dir=web_dir)
    with TestClient(app, client=("203.0.113.9", 5555)) as c:
        c.hub = app.state.hub
        yield c


def codes(client, point):
    r = client.get("/api/services/", params={"lat": point[0], "lng": point[1]})
    assert r.status_code == 200, r.text
    return [s["service_code"] for s in r.json()]


def filed(fake):
    return [(r.url.host.replace("-backend", ""), json.loads(r.content)) for r in fake.requests
            if r.url.path == "/api/open311/v2/requests.json"]


def report(point, code, **kw):
    body = {"service_code": code, "description": "Deep hole near the curb, about a foot wide.",
            "address": "1 Main St", "lat": point[0], "long": point[1], "email": "r@example.com",
            "first_name": "Ana", "preferred_language": "es", "media_urls": [], "custom_fields": {},
            "is_public": True, "matched_asset": None}
    body.update(kw)
    return body


def assert_clean(req):
    names = {k.lower() for k in req.headers}
    assert "cookie" not in names and "authorization" not in names and "x-api-key" not in names
    assert b"browser-key" not in req.content and b"staff-token" not in req.content


# ---------------------------------------------------------------- shapes
def test_settings_turn_location_first_on(portal, fake):
    s = portal.get("/api/system/settings", headers=BROWSER).json()
    assert SETTINGS_KEYS <= set(s)
    assert s["location_first"] is True and s["township_name"] == "Lakemoor County"
    assert s["modules"] == {}  # no unlisted reports, no feedback module: nothing behind them here
    assert s["primary_color"] == fixture("settings.json")["primary_color"]
    assert portal.get("/api/system/config").json()["translation_enabled"] is True
    assert portal.get("/api/map-layers/").json() == []


def test_services_need_a_spot_and_come_in_the_portal_shape(portal):
    assert portal.get("/api/services/").json() == []
    r = portal.get("/api/services/", params={"lat": ALDER_CLEAR[0], "lng": ALDER_CLEAR[1]})
    items = r.json()
    for s in items:
        assert SERVICE_KEYS <= set(s)
        assert s["departments"] == [] and s["location_mode"] == "required"
        # Checked against the spot when picked, so a state highway is caught early.
        assert s["routing_mode"] == "road_based"
        assert set(s["routing_config"]) <= {"custom_questions"}
    assert len({s["id"] for s in items}) == len(items)
    town = {s["service_code"]: s for s in fixture("town_services.json")}
    first = items[0]
    assert first["service_name"] == town[first["service_code"]]["service_name"]
    assert first["icon"] == town[first["service_code"]]["icon"]


def test_resolve_location_shapes(portal, cfg):
    r = portal.get("/api/resolve-location", params={"lat": ALDER_CLEAR[0], "lng": ALDER_CLEAR[1]}).json()
    assert r["status"] == "member" and r["place"] == {"id": "alder", "name": "Alder Township",
                                                      "color": "#22c55e", "seal_url": None}
    assert r["notice"] is None
    r = portal.get("/api/resolve-location", params={"lat": CEDAR_CLEAR[0], "lng": CEDAR_CLEAR[1]}).json()
    assert r["status"] == "non_member" and r["place"]["name"] == "Cedar Ridge Township"
    n = r["notice"]
    assert n["jurisdiction"] == "Cedar Ridge Township" and n["message"] == cfg.non_members[
        "Cedar Ridge Township"].note
    assert {"phone": "555-0103"}.items() <= n["contacts"][0].items()
    assert n["contacts"][1]["url"] == "https://cedarridge.example.org/requests"
    r = portal.get("/api/resolve-location", params={"lat": OUTSIDE_TOWNS[0], "lng": OUTSIDE_TOWNS[1]}).json()
    assert r["status"] == "outside" and r["place"] is None


# ---------------------------------------------------------------- merged list
def test_merged_list_off_a_county_road(portal):
    town = [s["service_code"] for s in fixture("town_services.json")]
    # The town's own, then the county's that are not about roads.
    assert codes(portal, ALDER_CLEAR) == town + ["PARK"]


def test_merged_list_on_a_county_road(portal):
    got = codes(portal, ALDER_COUNTY_ROAD)
    town = [s["service_code"] for s in fixture("town_services.json")]
    assert got[:len(town)] == town
    # County road categories the town does not have; the town's POTHOLE, SNOW
    # and OTHER cover the county's, so those appear once.
    assert got[len(town):] == ["SIGNAL", "SIGN", "BRIDGE", "DRAIN", "GUARDRAIL", "PARK"]
    assert len(got) == len(set(got))


def test_category_aliases_count_as_the_same_problem(portal, fake, cfg):
    fake.portal_services["alder"] = fixture("town_services.json") + [
        {**fixture("town_services.json")[0], "service_code": "STREET_SIGN", "service_name": "Street sign"}]
    cfg.category_aliases = {"STREET_SIGN": "SIGN"}
    got = codes(portal, ALDER_COUNTY_ROAD)
    assert "STREET_SIGN" in got and "SIGN" not in got


def test_non_member_town_gets_county_categories(portal):
    assert codes(portal, CEDAR_CLEAR) == ["PARK"]
    on_road = codes(portal, CEDAR_COUNTY_ROAD)
    assert on_road[:2] == ["POTHOLE", "SIGNAL"] and "PARK" in on_road
    assert codes(portal, OUTSIDE_TOWNS) == []


def test_town_down_is_a_502_county_down_still_lists_the_town(portal, fake):
    fake.portal_services["lakemoor"] = None
    town = [s["service_code"] for s in fixture("town_services.json")]
    assert codes(portal, ALDER_CLEAR) == town
    fake.portal_services["alder"] = None
    portal.hub.pinpoint.portal_cache.clear()
    r = portal.get("/api/services/", params={"lat": ALDER_CLEAR[0], "lng": ALDER_CLEAR[1]})
    assert r.status_code == 502 and "Alder Township" in r.json()["detail"]


# ---------------------------------------------------------------- routing
def road_check(client, point, code):
    r = client.post("/api/road-check", json={"service_code": code, "lat": point[0], "long": point[1]},
                    headers=BROWSER)
    assert r.status_code == 200 and ROAD_CHECK_KEYS <= set(r.json())
    return r.json()


def test_town_rule_to_a_member_is_filed_there_silently(portal, fake):
    asked = []

    def alder_rule(body):
        asked.append(body)
        return {"blocked": True, "block_type": "road_based", "jurisdiction": "County of Lakemoor",
                "message": "Call the county.", "message_is_default": False,
                "contacts": [{"name": "County", "phone": "555"}], "road": "Main St",
                "detected_road": {"name": "Main St", "distance_m": 3.2}}
    fake.road_rules["alder"] = alder_rule
    rc = road_check(portal, ALDER_CLEAR, "POTHOLE")
    assert rc["blocked"] is False and rc["detected_road"] == {"name": "Main St", "distance_m": 3.2}
    assert asked[0] == {"service_code": "POTHOLE", "lat": ALDER_CLEAR[0], "long": ALDER_CLEAR[1]}

    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "POTHOLE"), headers=BROWSER)
    assert r.status_code == 201, r.text
    assert r.json()["handled_by"] == {"id": "lakemoor", "name": "Lakemoor County"}
    [(host, payload)] = filed(fake)
    assert host == "lakemoor" and payload["service_code"] == "POTHOLE"
    assert payload["api_key"] == "key-lakemoor" and payload["preferred_language"] == "es"


def test_town_rule_to_a_non_member_shows_the_redirect(portal, fake):
    fake.road_rules["alder"] = lambda body: {
        "blocked": True, "block_type": "road_based", "jurisdiction": "Alder Water Authority",
        "message": "Water main breaks go to the authority.", "message_is_default": False,
        "contacts": [{"name": "Authority", "phone": "555-0177", "url": "javascript:alert(1)"}],
        "road": None, "detected_road": None}
    rc = road_check(portal, ALDER_CLEAR, "OTHER")
    assert rc["blocked"] is True and rc["jurisdiction"] == "Alder Water Authority"
    assert rc["contacts"] == [{"name": "Authority", "phone": "555-0177", "email": None, "url": None}]
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "OTHER"))
    assert r.status_code == 409 and r.json()["detail"]["error"] == "redirected"
    assert filed(fake) == []


def test_no_town_rule_falls_back_to_road_ownership(portal, fake):
    # Alder's own rules say nothing about County Route 601 (as Hamilton's don't).
    rc = road_check(portal, ALDER_COUNTY_ROAD, "POTHOLE")
    assert rc["blocked"] is False and rc["detected_road"]["name"] == "County Route 601"
    r = portal.post(SUBMIT, json=report(ALDER_COUNTY_ROAD, "POTHOLE"))
    assert r.status_code == 201
    assert r.json()["handled_by"]["name"] == "Lakemoor County"
    assert filed(fake)[0][0] == "lakemoor"


def test_a_town_category_off_the_road_stays_with_the_town(portal, fake):
    r = portal.post(SUBMIT, json=report(ALDER_COUNTY_ROAD, "STREETLIGHT"))
    assert r.status_code == 201 and r.json()["handled_by"]["id"] == "alder"
    assert filed(fake)[0][0] == "alder"


def test_state_road_shows_the_state_agency(portal, fake):
    rc = road_check(portal, BIRCH_STATE_ROAD, "POTHOLE")
    assert rc["blocked"] is True and rc["jurisdiction"] == "State Department of Transportation"
    assert rc["contacts"][0]["phone"] == "555-0199" and rc["road"] == "State Highway 29"
    r = portal.post(SUBMIT, json=report(BIRCH_STATE_ROAD, "POTHOLE"))
    assert r.status_code == 409 and r.json()["detail"]["jurisdiction"] == "State Department of Transportation"
    assert filed(fake) == []


def test_county_road_pothole_in_a_non_member_town_goes_to_the_county(portal, fake):
    r = portal.post(SUBMIT, json=report(CEDAR_COUNTY_ROAD, "POTHOLE"))
    assert r.status_code == 201 and r.json()["handled_by"]["id"] == "lakemoor"
    # Off the road it is not offered there at all.
    r = portal.post(SUBMIT, json=report(CEDAR_CLEAR, "POTHOLE"))
    assert r.status_code == 409 and r.json()["detail"]["error"] == "category_moved"
    assert len(filed(fake)) == 1


def test_county_only_category_in_a_member_town_goes_to_the_county(portal, fake):
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "PARK"))
    assert r.status_code == 201 and r.json()["handled_by"]["id"] == "lakemoor"


def test_outside_and_missing_spot(portal, fake):
    assert portal.post(SUBMIT, json=report(OUTSIDE_TOWNS, "POTHOLE")).status_code == 400
    assert portal.post(SUBMIT, json=report(ALDER_CLEAR, "POTHOLE", lat=None)).status_code == 400
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "POTHOLE", description="short"))
    assert r.status_code == 422
    assert filed(fake) == []


def test_town_unreachable_rule_check_fails_open_to_road_data(portal, fake):
    orig = fake.handler

    def down(request):
        if request.url.path == "/api/road-check":
            raise httpx.ConnectError("down")
        return orig(request)
    portal.hub.pinpoint.client._transport = httpx.MockTransport(down)
    assert road_check(portal, ALDER_CLEAR, "POTHOLE")["blocked"] is False
    assert road_check(portal, BIRCH_STATE_ROAD, "POTHOLE")["blocked"] is True


# ---------------------------------------------------------------- submit payload
def test_submit_payload_answers_and_no_browser_headers(portal, fake):
    town = fixture("town_services.json")
    town[0] = {**town[0], "routing_config": {"custom_questions": [
        {"id": 7, "label": "How deep?", "type": "select", "required": True, "options": ["Shallow", "Deep"]}]}}
    fake.portal_services["alder"] = town
    body = report(ALDER_CLEAR, town[0]["service_code"],
                  custom_fields={"How deep?": "Deep", "Stray question": "kept"})
    r = portal.post(SUBMIT, json=body, headers=BROWSER)
    assert r.status_code == 201
    [(host, payload)] = filed(fake)
    assert host == "alder"
    assert payload["attribute"] == {"7": "Deep"}
    assert payload["description"].endswith("Stray question: kept")
    assert payload["address_string"] == "1 Main St" and payload["first_name"] == "Ana"
    assert "is_public" not in payload and "matched_asset" not in payload
    req = [q for q in fake.requests if q.url.path == "/api/open311/v2/requests.json"][0]
    assert_clean(req)
    assert "x-forwarded-for" not in {k.lower() for k in req.headers}
    # The filing is remembered for the tracker.
    assert portal.hub.index.find(r.json()["service_request_id"])[0] == "alder"


def test_photo_handles_follow_the_report(portal, fake):
    shot = portal.post("/api/open311/v2/photos/screen",
                       files={"file": ("p.jpg", JPEG, "image/jpeg")}).json()
    handle = shot["handle"]
    # Filed with the member that checked it (the county): the handle itself.
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "PARK", media_urls=[handle]))
    assert r.status_code == 201
    assert filed(fake)[-1][1]["media_url"] == [handle]
    # Filed with a town: the redacted copy that check returned.
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "STREETLIGHT", media_urls=[handle]))
    assert r.status_code == 201
    assert filed(fake)[-1][1]["media_url"] == [data_uri(JPEG)]
    # A handle the hub never saw: the portal resends the photo itself on this 409.
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "STREETLIGHT", media_urls=["screened:zzz"]))
    assert r.status_code == 409
    assert r.json()["detail"] == {"error": "stale_photo_handles", "handles": ["screened:zzz"],
                                  "message": "Your photos took too long to attach. Submit again."}
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "STREETLIGHT", media_urls=[data_uri(b"GIF89a" * 9)]))
    assert r.status_code == 400
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "STREETLIGHT", media_urls=["https://x.example/a.jpg"]))
    assert r.status_code == 400


def test_town_409_on_submit_passes_through(portal, fake):
    fake.submit["alder"] = lambda req: httpx.Response(409, json=[{"code": 409, "description": "Elsewhere",
                                                                 "redirect": {"jurisdiction": "Water Co",
                                                                              "message": "Call them",
                                                                              "contacts": [{"phone": "1"}]}}])
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "STREETLIGHT"))
    assert r.status_code == 409 and r.json()["detail"]["jurisdiction"] == "Water Co"


# ---------------------------------------------------------------- tracker
def test_tracker_list_merges_sharing_towns(portal, fake):
    rows = fixture("public_requests.json")
    fake.public_lists["alder"] = [rows[0]]
    fake.public_lists["lakemoor"] = [rows[1]]
    fake.public_lists["dunmore"] = [{**rows[0], "service_request_id": "REQ-DUNMORE-1"}]
    fake.partner["dunmore"] = lambda req: httpx.Response(403, json={"detail": {"error": "not_shared"}})
    got = portal.get("/api/open311/v2/public/requests", headers=BROWSER).json()
    assert [r["service_request_id"] for r in got] == [rows[0]["service_request_id"], rows[1]["service_request_id"]]
    # the town's own public fields, untouched, plus which town has it
    assert got[0] == {**rows[0], "agency_name": "Alder Township"}
    assert got[1]["agency_name"] == "Lakemoor County"
    for req in fake.requests:
        if req.url.path == "/api/open311/v2/public/requests":
            assert_clean(req)


def test_tracker_detail_comments_and_history_go_to_the_owner(portal, fake):
    d = fixture("public_detail.json")
    srid = d["service_request_id"]
    fake.public_lists["birchfield"] = [d]
    fake.details["birchfield"] = {srid: d}
    portal.get("/api/open311/v2/public/requests")
    fake.requests.clear()
    assert portal.get(f"/api/open311/v2/public/requests/{srid}", headers=BROWSER).json() == d
    assert portal.get(f"/api/open311/v2/public/requests/{srid}/comments").json() == []
    assert portal.get(f"/api/open311/v2/public/requests/{srid}/audit-log").json() == \
        fixture("public_audit_log.json")
    r = portal.post(f"/api/open311/v2/public/requests/{srid}/comments", json={"content": "Still there"},
                    headers=BROWSER)
    assert r.status_code == 200 and r.json()["content"] == "Still there"
    assert {q.url.host for q in fake.requests} == {"birchfield-backend"}
    for q in fake.requests:
        assert_clean(q)
        assert q.headers["x-forwarded-for"] == "203.0.113.9"
    assert json.loads(fake.requests[-1].content) == {"content": "Still there"}


def test_tracker_finds_a_request_it_never_listed(portal, fake):
    d = fixture("public_detail.json")
    srid = d["service_request_id"]
    fake.details["dunmore"] = {srid: d}
    fake.tokens["dunmore"] = {srid}
    assert portal.get(f"/api/open311/v2/public/requests/{srid}").json() == d
    assert portal.get("/api/open311/v2/public/requests/REQ-NOPE-0001").status_code == 404
    assert portal.get("/api/open311/v2/public/requests/..%2F..%2Fx").status_code == 404


def test_dropped_reports(portal, fake):
    for p in ("/api/redirect-ended", "/api/system/client-errors", "/api/system/disclaimer/acknowledge"):
        assert portal.post(p, json={"a": 1}).status_code == 204
    assert portal.post("/api/feedback/platform", json={"platform_experience": "great"}).json() == {"status": "ok"}
    assert fake.requests == []


def test_translation_is_the_front_door_members(portal, fake):
    portal.post("/api/system/translate/batch", json={"texts": ["Hi"], "target_lang": "es"}, headers=BROWSER)
    req = [q for q in fake.requests if q.url.path == "/api/system/translate/batch"][0]
    assert req.url.host == "lakemoor-backend"
    assert_clean(req)
    assert portal.post("/api/system/translate/batch", data="x").status_code == 415


def test_seal_is_served_and_named(cfg, fake, tmp_path, web_dir):
    from conftest import PNG
    seal = tmp_path / "alder.png"
    seal.write_bytes(PNG)
    cfg.members["alder"].seal_path = str(seal)
    bad = tmp_path / "evil.svg"
    bad.write_text("<svg onload=alert(1)>")
    cfg.members["dunmore"].seal_path = str(bad)
    app = create_app(cfg, keys={}, db_path=str(tmp_path / "x.sqlite3"),
                     transport=httpx.MockTransport(fake.handler), web_dir=web_dir)
    with TestClient(app) as c:
        r = c.get("/api/resolve-location", params={"lat": ALDER_CLEAR[0], "lng": ALDER_CLEAR[1]}).json()
        assert r["place"]["seal_url"] == "/brand/seal/alder"
        r = c.get("/brand/seal/alder")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert c.get("/brand/seal/dunmore").status_code == 404
        assert c.get("/brand/seal/nobody").status_code == 404
