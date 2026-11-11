"""HTTP surface: resolve, services, route, geocode, config, headers."""
import httpx

from conftest import ALDER_CLEAR, ALDER_COUNTY_ROAD, BIRCH_STATE_ROAD, CEDAR_CLEAR, CEDAR_COUNTY_ROAD


def test_config_has_no_secrets(client):
    r = client.get("/api/config")
    assert r.status_code == 200
    text = r.text
    assert "key-alder" not in text and "HUB_KEY" not in text and "backend" not in text
    body = r.json()
    assert body["county"]["name"] == "Lakemoor County"
    assert {m["id"] for m in body["members"]} == {"lakemoor", "alder", "birchfield", "dunmore"}


def test_security_headers(client):
    for path in ("/", "/api/config", "/assets/frontdoor-x.js", "/static/favicon.svg", "/api/nope"):
        r = client.get(path)
        csp = r.headers["content-security-policy"]
        policy = dict(d.strip().split(" ", 1) for d in csp.split(";"))
        assert policy["frame-ancestors"] == "'none'" and "'unsafe-inline'" not in policy["script-src"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "geolocation=(self)" in r.headers["permissions-policy"]
        assert r.headers["x-robots-tag"].startswith("noindex")


def test_resolve(client):
    r = client.get("/api/resolve", params={"lat": ALDER_CLEAR[0], "lng": ALDER_CLEAR[1]}).json()
    assert r["status"] == "member" and r["member"]["display_name"] == "Alder Township"
    r = client.get("/api/resolve", params={"lat": 39.0, "lng": -74.9}).json()
    assert r["status"] == "outside"


def test_services_with_attributes(client):
    r = client.get("/api/services/alder")
    assert r.status_code == 200
    svcs = {s["service_code"]: s for s in r.json()["services"]}
    assert svcs["pothole"]["attributes"][0]["code"] == "q1"
    assert svcs["pothole"]["attributes"][0]["values"][1]["key"] == "Large"
    assert svcs["street_sign"]["attributes"] == []
    road = client.get("/api/services/lakemoor", params={"scope": "road"}).json()["services"]
    assert {s["service_code"] for s in road} == {"POTHOLE", "ROAD_SIGN"}


def test_services_are_cached(client, fake):
    client.get("/api/services/alder")
    n = len(fake.calls)
    client.get("/api/services/alder")
    assert len(fake.calls) == n


def test_services_unavailable(client, fake):
    fake.services["birchfield"] = {"list": None, "defs": {}}  # 200 with a non-list body
    r = client.get("/api/services/birchfield")
    assert r.status_code == 502
    assert r.json()["member"]["phone"] == "555-0102"


def test_route_county_road(client):
    r = client.post("/api/route", json={"lat": ALDER_COUNTY_ROAD[0], "lng": ALDER_COUNTY_ROAD[1],
                                        "member": "alder", "service_code": "pothole"})
    assert r.status_code == 200
    body = r.json()
    assert body["action"] == "file" and body["member"]["id"] == "lakemoor" and body["changed"]
    assert body["service_code"] == "POTHOLE" and body["service"]["service_name"] == "County pothole"


def test_route_non_road_category_on_county_road(client):
    body = client.post("/api/route", json={"lat": ALDER_COUNTY_ROAD[0], "lng": ALDER_COUNTY_ROAD[1],
                                           "member": "alder", "service_code": "trash"}).json()
    assert body["member"]["id"] == "alder" and not body["changed"]


def test_route_agency(client):
    body = client.post("/api/route", json={"lat": BIRCH_STATE_ROAD[0], "lng": BIRCH_STATE_ROAD[1],
                                           "member": "birchfield", "service_code": "pothole"}).json()
    assert body["action"] == "agency" and body["agency"]["name"].startswith("State")


def test_route_refuses_a_member_that_does_not_cover_the_point(client):
    r = client.post("/api/route", json={"lat": CEDAR_CLEAR[0], "lng": CEDAR_CLEAR[1],
                                        "member": "alder", "service_code": "trash"})
    assert r.status_code == 400 and r.json()["error"] == "not_here"
    # but the county's road offer is allowed on a county road in a non-member town
    r = client.post("/api/route", json={"lat": CEDAR_COUNTY_ROAD[0], "lng": CEDAR_COUNTY_ROAD[1],
                                        "member": "lakemoor", "service_code": "POTHOLE"})
    assert r.status_code == 200 and r.json()["member"]["id"] == "lakemoor"


def test_route_bbox_enforced(client):
    r = client.post("/api/route", json={"lat": 39.0, "lng": -74.9, "member": "alder", "service_code": "trash"})
    assert r.status_code == 400 and r.json()["error"] == "out_of_area"


def test_geocode_filters_to_bbox_and_caches(client, geocode_answer):
    geocode_answer["answer"] = {"result": {"addressMatches": [
        {"matchedAddress": "1 MAIN ST, ALDER", "coordinates": {"x": -74.97, "y": 40.17}},
        {"matchedAddress": "1 MAIN ST, ELSEWHERE", "coordinates": {"x": -80.0, "y": 35.0}},
    ]}}
    r = client.get("/api/geocode", params={"q": "1 Main St"})
    assert r.status_code == 200
    assert [x["label"] for x in r.json()["results"]] == ["1 MAIN ST, ALDER"]
    client.get("/api/geocode", params={"q": "1  main st"})
    assert geocode_answer["calls"] == 1


def test_geocode_failure(client, geocode_answer):
    geocode_answer["answer"] = httpx.ReadTimeout("slow")
    r = client.get("/api/geocode", params={"q": "2 Main St"})
    assert r.status_code == 502


def test_validation_does_not_echo_values(client):
    r = client.post("/api/route", json={"lat": "secret-value", "lng": 1, "member": "a", "service_code": "b"})
    assert r.status_code == 422 and "secret-value" not in r.text


def test_pages(client):
    for p in ("/", "/find", "/county"):
        r = client.get(p)
        assert r.status_code == 200 and "<script" in r.text
        assert "<script>" not in r.text  # no inline scripts
    assert client.get("/assets/frontdoor-x.js").status_code == 200
    assert client.get("/static/report.js").status_code == 404  # the old hand-built UI is gone


def test_unbuilt_page_says_so(cfg, tmp_path):
    from app.main import create_app
    from fastapi.testclient import TestClient
    app = create_app(cfg, keys={}, db_path=str(tmp_path / "x.sqlite3"), web_dir=tmp_path / "empty")
    with TestClient(app) as c:
        assert c.get("/").status_code == 503


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["members"]["alder"]["key_configured"] is True
    assert "key-alder" not in r.text


def test_health_probes_members_in_background(client, fake):
    client.get("/health")
    import time
    for _ in range(50):
        body = client.get("/health").json()
        if body["members"]["alder"]["state"] != "unknown":
            break
        time.sleep(0.02)
    assert body["members"]["alder"]["state"] == "ok"
