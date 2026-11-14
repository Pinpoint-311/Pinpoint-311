"""Bounds on what visitors can make the hub hold or ask of the towns."""
import asyncio

import httpx
import pytest

from app import portal_api
from app.pinpoint import TTLCache
from app.ratelimit import SlidingWindow, limit_key
from conftest import ALDER_CLEAR, fixture
from test_portal_api import SUBMIT, portal, report  # noqa: F401  (fixture)


# ---------------------------------------------------------------- caches
def test_ttl_cache_is_capped_and_drops_its_locks():
    now = [0.0]
    c = TTLCache(60.0, clock=lambda: now[0], size=3)

    async def run():
        for i in range(10):
            async def fetch(i=i):
                return i
            assert await c.get(("k", i), fetch) == i
            now[0] += 1

    asyncio.run(run())
    assert list(c.values) == [("k", 7), ("k", 8), ("k", 9)]
    assert c.locks == {}


def test_ttl_cache_one_fetch_in_flight():
    c = TTLCache(60.0)
    calls = []

    async def fetch():
        calls.append(1)
        await asyncio.sleep(0.01)
        return "v"

    async def run():
        return await asyncio.gather(*(c.get("k", fetch) for _ in range(5)))

    assert asyncio.run(run()) == ["v"] * 5 and len(calls) == 1 and c.locks == {}


# ---------------------------------------------------------------- tracker list
def _public_calls(fake):
    return [r for r in fake.requests if r.url.path == "/api/open311/v2/public/requests"]


def test_tracker_filters_in_the_hub_one_call_per_town(portal, fake):  # noqa: F811
    rows = fixture("public_requests.json")
    fake.public_lists["alder"] = [{**rows[0], "status": "open", "service_code": "pothole"},
                                  {**rows[1], "status": "closed", "service_code": "trash"}]
    all_rows = portal.get("/api/open311/v2/public/requests").json()
    assert len(all_rows) == 2
    got = portal.get("/api/open311/v2/public/requests", params={"status": "closed"}).json()
    assert [r["status"] for r in got] == ["closed"]
    got = portal.get("/api/open311/v2/public/requests", params={"service_code": "pothole, x"}).json()
    assert [r["service_code"] for r in got] == ["pothole"]
    for i in range(5):
        portal.get("/api/open311/v2/public/requests", params={"status": f"s{i}", "service_code": f"c{i}"})
    calls = _public_calls(fake)
    # One unfiltered call per town, whatever the visitors asked for.
    assert len(calls) == len({c.url.host for c in calls}) and all(not c.url.params for c in calls)


@pytest.mark.parametrize("answer", [
    lambda r: httpx.Response(401, json={"detail": {"error": "invalid_key"}}),
    lambda r: httpx.Response(403, json={"detail": {"error": "read_not_permitted"}}),
    lambda r: httpx.Response(500),
])
def test_tracker_lists_only_towns_that_said_yes(portal, fake, answer):  # noqa: F811
    rows = fixture("public_requests.json")
    fake.public_lists["alder"] = [rows[0]]
    fake.public_lists["dunmore"] = [{**rows[0], "service_request_id": "REQ-DUNMORE-1"}]
    fake.partner["dunmore"] = answer
    got = portal.get("/api/open311/v2/public/requests").json()
    assert [r["service_request_id"] for r in got] == [rows[0]["service_request_id"]]
    assert not [c for c in _public_calls(fake) if c.url.host == "dunmore-backend"]


def test_tracker_skips_a_town_whose_sharing_check_is_down(portal, fake):  # noqa: F811
    def down(request):
        raise httpx.ConnectError("down")
    fake.partner["alder"] = down
    fake.public_lists["alder"] = [fixture("public_requests.json")[0]]
    assert portal.get("/api/open311/v2/public/requests").json() == []


# ---------------------------------------------------------------- language
def _langs(fake):
    return [r.headers.get("accept-language") for r in fake.requests if r.url.path == "/api/services/"]


@pytest.mark.parametrize("header,sent", [("es-MX,es;q=0.9", "es"), ("es", "es"), ("fr-FR", "en"),
                                         ("zz", "en"), ("en-GB", "en")])
def test_only_county_languages_reach_the_towns(portal, fake, header, sent):  # noqa: F811
    portal.get("/api/services/", params={"lat": ALDER_CLEAR[0], "lng": ALDER_CLEAR[1]},
               headers={"Accept-Language": header})
    assert set(_langs(fake)) == {sent}
    keys = {k[2] for k in portal.hub.pinpoint.portal_cache.values if k[0] == "services"}
    assert keys == {sent}


# ---------------------------------------------------------------- body size, concurrency
def test_portal_submit_cap_is_the_towns(portal, fake):  # noqa: F811
    assert portal_api.PORTAL_SUBMIT_MAX == 13 * 1024 * 1024
    big = b'{"x":"' + b"a" * (13 * 1024 * 1024) + b'"}'
    r = portal.post(SUBMIT, content=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_heavy_requests_wait_then_get_a_503(portal, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(portal_api, "HEAVY_WAIT", 0.05)
    portal.hub.heavy_slots = asyncio.Semaphore(0)  # every slot taken
    r = portal.post(SUBMIT, json=report(ALDER_CLEAR, "POTHOLE"))
    assert r.status_code == 503 and "Try again" in r.json()["detail"] and r.headers["retry-after"]
    r = portal.post("/api/open311/v2/photos/screen", files={"file": ("p.jpg", b"\xff\xd8\xff0", "image/jpeg")})
    assert r.status_code == 503
    assert not [q for q in fake.requests if q.method == "POST"]
    # A slot frees up: handled, and the slot given back.
    portal.hub.heavy_slots = asyncio.Semaphore(1)
    assert portal.post(SUBMIT, json=report(ALDER_CLEAR, "POTHOLE")).status_code == 201
    assert portal.hub.heavy_slots._value == 1


# ---------------------------------------------------------------- unknown ids
def _token_calls(fake):
    return [c for c in fake.calls if c[2].startswith("/api/open311/v2/tokens/")]


def test_unknown_ids_are_not_re_asked_of_every_town(portal, fake):  # noqa: F811
    assert portal.get("/api/open311/v2/public/requests/REQ-NOPE-0001").status_code == 404
    n = len(_token_calls(fake))
    assert n == len(portal.hub.cfg.members)
    assert portal.get("/api/open311/v2/public/requests/req-nope-0001").status_code == 404
    assert portal.get("/api/find", params={"id": "REQ-NOPE-0001"}).status_code == 404
    assert len(_token_calls(fake)) == n
    # After the minute it is asked again (it may have been filed since).
    for k in portal.hub.pinpoint.not_found:
        portal.hub.pinpoint.not_found[k] -= 61
    fake.tokens["dunmore"] = {"REQ-NOPE-0001"}
    assert portal.get("/api/find", params={"id": "REQ-NOPE-0001"}).json()["member"]["id"] == "dunmore"


# ---------------------------------------------------------------- rate limits
def test_flood_evicts_the_idlest_not_everyone():
    now = [0.0]
    w = SlidingWindow({"default": (2, 60.0)}, clock=lambda: now[0], max_keys=100)
    w.check("default", "198.51.100.1")
    w.check("default", "198.51.100.1")
    for i in range(300):
        w.check("default", f"10.0.{i // 250}.{i % 250}")
        w.check("default", "198.51.100.1")  # the regular keeps hitting
    assert len(w.hits) <= 101
    # Still limited: its bucket survived the flood.
    assert w.check("default", "198.51.100.1") is not None


def test_ipv6_clients_are_counted_by_their_64():
    assert limit_key("2001:db8:1:2:aaaa::1") == limit_key("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert limit_key("2001:db8:1:3::1") != limit_key("2001:db8:1:2::1")
    assert limit_key("::ffff:198.51.100.7") == "198.51.100.7"
    assert limit_key("198.51.100.7") == "198.51.100.7"
    assert limit_key("unknown") == "unknown"
    w = SlidingWindow({"default": (2, 60.0)})
    assert w.check("default", "2001:db8::1") is None
    assert w.check("default", "2001:db8::2") is None
    assert w.check("default", "2001:db8::3") is not None
