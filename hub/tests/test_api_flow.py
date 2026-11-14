"""HTTP surface: resolve, services, route, geocode, config, headers."""
import httpx
import pytest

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
    for path in ("/", "/api/config", "/assets/index-x.js", "/static/favicon.svg", "/api/nope"):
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
    import base64
    import hashlib
    for p in ("/", "/privacy", "/terms", "/accessibility"):
        r = client.get(p)
        assert r.status_code == 200 and 'src="/assets/index-x.js"' in r.text
        assert r.headers["cache-control"] == "no-cache"
    # The build's one inline script (service-worker registration) runs by hash;
    # inline script in general stays off.
    csp = dict(d.strip().split(" ", 1) for d in r.headers["content-security-policy"].split(";"))
    digest = base64.b64encode(hashlib.sha256(b"navigator.serviceWorker;").digest()).decode()
    assert f"'sha256-{digest}'" in csp["script-src"] and "'unsafe-inline'" not in csp["script-src"]
    assert csp["worker-src"].startswith("'self'")
    assert client.get("/assets/index-x.js").status_code == 200
    for f in ("/pinpoint311_icon.png", "/sw.js", "/third-party-licenses.txt"):
        assert client.get(f).status_code == 200, f
    assert client.get("/static/report.js").status_code == 404  # the old hand-built UI is gone
    # The overview and "find" are the portal's tracker now.
    for p in ("/county", "/find"):
        r = client.get(p, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "/#track"


def test_no_staff_side(client, fake):
    """No staff pages and no staff or login APIs: nothing behind them exists here."""
    for p in ("/staff", "/admin", "/login", "/research", "/setup", "/staff/request/REQ-1", "/index.html",
              "/api/auth/login", "/api/auth/me", "/api/auth/status", "/api/users/me", "/api/services/all",
              "/api/open311/v2/staff/requests", "/api/open311/v2/requests/REQ-1/audit-log", "/..%2fapp%2fmain.py"):
        r = client.get(p)
        assert r.status_code == 404, p
        assert "root" not in r.text
    assert client.post("/api/auth/login", data={"username": "a", "password": "b"}).status_code in (404, 405)
    assert not any(c[2].startswith(("/api/auth", "/api/users")) for c in fake.calls)


def test_unbuilt_page_says_so(cfg, tmp_path):
    from app.main import create_app
    from fastapi.testclient import TestClient
    app = create_app(cfg, keys={}, db_path=str(tmp_path / "x.sqlite3"), web_dir=tmp_path / "empty")
    with TestClient(app) as c:
        assert c.get("/").status_code == 503


@pytest.fixture
def local(cfg, fake, tmp_path, web_dir):
    """The hub as Docker's healthcheck sees it: from loopback, no proxy in between."""
    from app.main import create_app
    from fastapi.testclient import TestClient
    app = create_app(cfg, keys={mid: f"key-{mid}" for mid in cfg.members}, db_path=str(tmp_path / "l.sqlite3"),
                     transport=httpx.MockTransport(fake.handler), web_dir=web_dir)
    with TestClient(app, client=("127.0.0.1", 40000)) as c:
        yield c


def test_health(local):
    r = local.get("/health")
    assert r.status_code == 200
    assert r.json()["members"]["alder"]["key_configured"] is True
    assert "key-alder" not in r.text


def test_health_is_minimal_from_outside(client, local):
    # The test client is a public address; through the proxy a loopback
    # peer still carries X-Forwarded-For.
    for c, headers in ((client, {}), (local, {"X-Forwarded-For": "198.51.100.7"})):
        r = c.get("/health", headers=headers)
        assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_health_probes_members_in_background(local, fake):
    local.get("/health")
    import time
    for _ in range(50):
        body = local.get("/health").json()
        if body["members"]["alder"]["state"] != "unknown":
            break
        time.sleep(0.02)
    assert body["members"]["alder"]["state"] == "ok"
