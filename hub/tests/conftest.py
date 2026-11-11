"""Offline fixtures: the fictional example county and a fake Pinpoint per member."""
import base64
import json
import sys
from pathlib import Path
from typing import Callable, Dict, Optional

import httpx
import pytest
from fastapi.testclient import TestClient

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))

from app.config import load_config  # noqa: E402
from app.main import create_app  # noqa: E402

# Points in the example geodata (see example/*.geojson).
ALDER_CLEAR = (40.18, -74.98)          # member town, km from any road
ALDER_COUNTY_ROAD = (40.1501, -74.98)  # ~11 m from County Route 601 (C)
ALDER_NEAR_MISS = (40.1504, -74.98)    # ~44 m from County Route 601
BIRCH_STATE_ROAD = (40.18, -74.8501)   # ~8 m from State Highway 29 (S)
CEDAR_CLEAR = (40.24, -74.98)          # non-member town
CEDAR_COUNTY_ROAD = (40.24, -74.9501)  # non-member town, on County Route 602
OUTSIDE_TOWNS = (40.09, -74.9)         # inside the bbox, outside every town

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    """A real town's answer (mercerdemo, Nov 2026; public endpoints, no personal data)."""
    return json.loads((FIXTURES / name).read_text())


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


def data_uri(raw: bytes, mime="image/jpeg") -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def default_services(prefix=""):
    return {
        "list": [
            {"service_code": "pothole", "service_name": "Pothole", "description": "Holes", "metadata": True},
            {"service_code": "street_sign", "service_name": "Street sign", "description": None, "metadata": False},
            {"service_code": "trash", "service_name": "Missed trash", "description": None, "metadata": True},
            {"service_code": "POTHOLE", "service_name": "County pothole", "metadata": False},
            {"service_code": "ROAD_SIGN", "service_name": "County sign", "metadata": False},
        ],
        "defs": {
            "pothole": {"service_code": "pothole", "location_mode": "required", "attributes": [
                {"variable": True, "code": "q1", "datatype": "singlevaluelist", "required": True,
                 "datatype_description": "", "order": 1, "description": "How big?",
                 "values": [{"key": "Small", "name": "Small"}, {"key": "Large", "name": "Large"}]},
                {"variable": True, "code": "q2", "datatype": "number", "required": False,
                 "datatype_description": "inches", "order": 2, "description": "Depth"},
            ]},
            "trash": {"service_code": "trash", "attributes": []},
        },
    }


class FakePinpoint:
    """Routes by host (alder-backend, lakemoor-backend, ...)."""

    def __init__(self):
        self.services: Dict[str, dict] = {}
        self.submit: Dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.partner: Dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.tokens: Dict[str, set] = {}
        self.calls = []
        self.requests = []  # the full httpx.Request, for header checks
        self.gis = {"map_provider": "esri", "map_credentials": {"apiKey": "browser-key"},
                    "map_provider_missing": [], "township_boundary": None}
        # The portal's own shapes, per host. Towns answer with Hamilton's
        # real categories, the county member with the real county's.
        self.portal_services: Dict[str, list] = {}
        self.road_rules: Dict[str, Callable[[dict], dict]] = {}
        self.public_lists: Dict[str, list] = {}
        self.details: Dict[str, dict] = {}

    def portal_list(self, host):
        if host in self.portal_services:
            return self.portal_services[host]
        return fixture("county_services.json" if host == "lakemoor" else "town_services.json")

    def handler(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host.replace("-backend", "")
        path = request.url.path
        self.calls.append((request.method, host, path))
        self.requests.append(request)
        if path == "/api/gis/config":
            return httpx.Response(200, json=self.gis)
        if path == "/api/gis/geocode":
            far = "far" in request.url.params.get("address", "")
            return httpx.Response(200, json={"lat": 10.0 if far else 40.18, "lng": -74.98,
                                             "formatted_address": "1 Main St", "place_id": None})
        if path == "/api/gis/reverse-geocode":
            return httpx.Response(200, json={"lat": 40.18, "lng": -74.98, "formatted_address": "1 Main St"})
        if path == "/api/open311/v2/photos/screen" and request.method == "POST":
            return httpx.Response(200, json={"handle": "screened:h1", "status": "ready",
                                             "preview": data_uri(JPEG)})
        if path == "/api/services/":
            lst = self.portal_list(host)
            return httpx.Response(200, json=lst) if lst is not None else httpx.Response(503)
        if path == "/api/road-check" and request.method == "POST":
            body = json.loads(request.content)
            rule = self.road_rules.get(host)
            return httpx.Response(200, json=rule(body) if rule else fixture("road_check_clear.json"))
        if path == "/api/system/settings":
            return httpx.Response(200, json=fixture("settings.json"))
        if path == "/api/system/config":
            return httpx.Response(200, json={"translation_enabled": True, "app_version": "x"})
        if path == "/api/open311/v2/public/requests":
            return httpx.Response(200, json=self.public_lists.get(host, []))
        if path.startswith("/api/open311/v2/public/requests/"):
            rest = path[len("/api/open311/v2/public/requests/"):]
            srid, _, sub = rest.partition("/")
            if srid not in self.details.get(host, {}):
                return httpx.Response(404, json={"detail": "Request not found"})
            if sub == "comments" and request.method == "POST":
                return httpx.Response(200, json={"id": 1, "author_type": "resident", "username": "Resident",
                                                 "content": json.loads(request.content)["content"],
                                                 "visibility": "external", "created_at": None, "updated_at": None})
            if sub == "comments":
                return httpx.Response(200, json=[])
            if sub == "audit-log":
                return httpx.Response(200, json=fixture("public_audit_log.json"))
            return httpx.Response(200, json=self.details[host][srid])
        svc = self.services.get(host, default_services())
        if path == "/api/open311/v2/services.json":
            return httpx.Response(200, json=svc["list"])
        if path.startswith("/api/open311/v2/services/"):
            code = path.rsplit("/", 1)[1][:-5]
            d = svc["defs"].get(code)
            return httpx.Response(200, json=d) if d else httpx.Response(404, json=[{"code": 404, "description": "nf"}])
        if path == "/api/open311/v2/requests.json" and request.method == "POST":
            fn = self.submit.get(host)
            if fn:
                return fn(request)
            return httpx.Response(201, json=[{"service_request_id": f"REQ-20261110-{host[:4].upper()}0001",
                                              "service_notice": None, "account_id": None}])
        if path == "/api/open311/v2/partner/requests":
            fn = self.partner.get(host)
            if fn:
                return fn(request)
            return httpx.Response(200, json={"sharing": True, "town": host, "requests": []})
        if path.startswith("/api/open311/v2/tokens/"):
            srid = path.rsplit("/", 1)[1][:-5]
            if srid in self.tokens.get(host, set()):
                return httpx.Response(200, json=[{"service_request_id": srid, "token": srid}])
            return httpx.Response(404, json=[{"code": 404, "description": "Service request not found"}])
        return httpx.Response(404)


@pytest.fixture
def cfg():
    return load_config(str(HUB / "config.example.json"))


@pytest.fixture
def fake():
    return FakePinpoint()


@pytest.fixture
def geocode_answer():
    box = {"answer": {"result": {"addressMatches": []}}, "calls": 0}
    return box


@pytest.fixture
def web_dir(tmp_path):
    """Stands in for the portal build (frontend/dist)."""
    d = tmp_path / "web"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(
        '<!doctype html><html><head><script type="module" src="/assets/index-x.js"></script>'
        '<script type="application/ld+json">{"a": 1}</script>'
        '</head><body><div id="root"></div><script>navigator.serviceWorker;</script></body></html>')
    (d / "assets" / "index-x.js").write_text("export {};")
    (d / "pinpoint311_icon.png").write_bytes(PNG)
    (d / "sw.js").write_text("self;")
    (d / "third-party-licenses.txt").write_text("MIT")
    return d


@pytest.fixture
def client(cfg, fake, geocode_answer, tmp_path, web_dir):
    def geo_handler(request):
        geocode_answer["calls"] += 1
        a = geocode_answer["answer"]
        if isinstance(a, Exception):
            raise a
        return httpx.Response(200, json=a)

    keys = {mid: f"key-{mid}" for mid in cfg.members}
    app = create_app(cfg, keys=keys, db_path=str(tmp_path / "hub.sqlite3"),
                     transport=httpx.MockTransport(fake.handler),
                     geocode_transport=httpx.MockTransport(geo_handler), web_dir=web_dir)
    with TestClient(app, client=("203.0.113.9", 5555)) as c:
        c.hub = app.state.hub
        yield c


def submit_body(point=ALDER_CLEAR, member="alder", code="trash", **kw):
    body = {"lat": point[0], "lng": point[1], "member": member, "service_code": code,
            "description": "Bins were not collected this week."}
    body.update(kw)
    return body
