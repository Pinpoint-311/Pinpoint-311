"""Calls relayed to the front-door member on a resident's behalf: map settings,
address search and the photo check."""
import httpx
import pytest

from app.main import build_csp
from conftest import ALDER_CLEAR

SCREEN = "/api/open311/v2/photos/screen"


def relayed(fake):
    return [r for r in fake.requests if r.url.path.startswith(("/api/gis/", SCREEN))]


def test_relays_whitelisted_paths_to_the_portal_member(client, fake):
    r = client.get("/api/gis/config", headers={"Cookie": "session=abc", "Authorization": "Bearer t"})
    assert r.status_code == 200 and r.json()["map_provider"] == "esri"
    assert r.headers["cache-control"] == "no-store"
    # Each participating town's outline, in its colour, for the location map.
    outlines = {o["name"]: o for o in r.json()["region_outlines"]}
    assert set(outlines) == {"Alder Township", "Birchfield Borough", "Dunmore City"}
    assert outlines["Alder Township"]["color"] == "#22c55e"
    assert outlines["Alder Township"]["geojson"]["geometry"]["type"] in ("Polygon", "MultiPolygon")
    r = client.get("/api/gis/geocode", params={"address": "1 Main St"},
                   headers={"Cookie": "session=abc", "Authorization": "Bearer t", "X-Forwarded-For": "6.6.6.6"})
    assert r.status_code == 200 and r.json()["formatted_address"] == "1 Main St"
    r = client.get("/api/gis/reverse-geocode", params={"lat": ALDER_CLEAR[0], "lng": ALDER_CLEAR[1]})
    assert r.status_code == 200
    r = client.post(SCREEN, files={"file": ("p.jpg", b"\xff\xd8\xff" + b"0" * 100, "image/jpeg")},
                    headers={"Cookie": "session=abc"})
    assert r.status_code == 200 and r.json()["status"] == "ready"

    sent = relayed(fake)
    assert [r.url.path for r in sent] == ["/api/gis/config", "/api/gis/geocode",
                                          "/api/gis/reverse-geocode", SCREEN]
    # The map settings are the member's public config, fetched once and cached
    # for everyone; nothing of this resident's goes with it.
    assert "x-forwarded-for" not in sent[0].headers
    sent = sent[1:]
    # The county member serves them by default (no frontdoor.member in the example).
    assert {r.url.host for r in sent} == {"lakemoor-backend"}
    for req in sent:
        names = {k.lower() for k in req.headers}
        assert "cookie" not in names and "authorization" not in names
        assert "api_key" not in str(req.url) and b"key-" not in req.content
        # Only the resident's own address (the peer: the forged header is not believed).
        assert req.headers["x-forwarded-for"] == "203.0.113.9"
    assert sent[-1].headers["content-type"].startswith("multipart/form-data")


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/users/me"), ("POST", "/api/open311/v2/requests.json"),
    ("GET", "/api/open311/v2/services.json"), ("GET", "/api/gis/osm/search"), ("POST", "/api/gis/config"),
    ("GET", "/api/map-layers/all"), ("DELETE", SCREEN), ("GET", "/api/services/all"),
    ("POST", "/api/system/settings"), ("GET", "/api/open311/v2/staff/requests"),
    ("GET", "/api/system/translate/auto"), ("POST", "/api/roads/seed"),
])
def test_everything_else_is_not_relayed(client, fake, method, path):
    r = client.request(method, path)
    assert r.status_code in (404, 405)
    assert relayed(fake) == [] and not any(c[2] == path for c in fake.calls)


def test_geocoding_is_limited_to_the_county(client, fake):
    r = client.get("/api/gis/geocode", params={"address": "far away"})
    assert r.status_code == 404
    r = client.get("/api/gis/reverse-geocode", params={"lat": 10.0, "lng": 10.0})
    assert r.status_code == 404
    assert [r.url.path for r in relayed(fake)] == ["/api/gis/geocode"]


def test_photo_screen_wants_a_file_upload(client, fake):
    assert client.post(SCREEN, json={"x": 1}).status_code == 415
    assert relayed(fake) == []


def test_upstream_down_or_odd_is_a_json_502(client, fake):
    fake.gis = None
    orig = fake.handler

    def down(request):
        if request.url.path == "/api/gis/config":
            raise httpx.ConnectError("down")
        if request.url.path == "/api/gis/geocode":
            return httpx.Response(500, text="<html>oops</html>", headers={"content-type": "text/html"})
        return orig(request)
    client.hub.pinpoint.client._transport = httpx.MockTransport(down)
    r = client.get("/api/gis/config")
    assert r.status_code == 502 and "didn't respond" in r.json()["detail"]
    r = client.get("/api/gis/geocode", params={"address": "1 Main St"})
    assert r.status_code == 502 and "oops" not in r.text


def test_frontdoor_member_is_configurable(cfg, fake, tmp_path, web_dir):
    from fastapi.testclient import TestClient
    from app.main import create_app
    cfg.frontdoor.member = "alder"
    app = create_app(cfg, keys={}, db_path=str(tmp_path / "x.sqlite3"),
                     transport=httpx.MockTransport(fake.handler), web_dir=web_dir)
    with TestClient(app) as c:
        assert c.get("/api/gis/config").status_code == 200
    assert relayed(fake)[0].url.host == "alder-backend"


def test_photo_screen_body_cap_and_rate_limit(client, fake):
    big = b"\xff\xd8\xff" + b"0" * (14 * 1024 * 1024)
    assert client.post(SCREEN, files={"file": ("p.jpg", big, "image/jpeg")}).status_code == 413
    client.hub.limiter.reset()
    codes = [client.post(SCREEN, files={"file": ("p.jpg", b"\xff\xd8\xff0", "image/jpeg")}).status_code
             for _ in range(13)]
    assert codes[:12] == [200] * 12 and codes[12] == 429


def test_csp_admits_only_the_configured_map_vendor():
    none = build_csp(None)
    assert "arcgis" not in none and "googleapis" not in none and "'unsafe-eval'" not in none
    assert "worker-src 'self'" in none  # the portal's own service worker
    esri = dict(d.strip().split(" ", 1) for d in build_csp("esri").split(";"))
    assert "https://js.arcgis.com" in esri["script-src"] and "googleapis" not in esri["script-src"]
    assert "'unsafe-inline'" not in esri["script-src"] and "'unsafe-inline'" in esri["style-src"]
    assert "blob:" in esri["connect-src"]
    google = build_csp("google")
    assert "https://maps.googleapis.com" in google and "arcgis" not in google


def test_csp_header_follows_config(cfg, tmp_path, web_dir):
    from fastapi.testclient import TestClient
    from app.main import create_app
    cfg.frontdoor.map_provider = "esri"
    app = create_app(cfg, keys={}, db_path=str(tmp_path / "x.sqlite3"), web_dir=web_dir)
    with TestClient(app) as c:
        assert "https://js.arcgis.com" in c.get("/").headers["content-security-policy"]
