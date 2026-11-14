"""County view: one member sharing, one not, one down; filters."""
from datetime import datetime, timedelta, timezone

import httpx


def _req(i, status="open", name="Pothole", days_ago=1):
    t = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    return {"service_request_id": f"REQ-A-{i:04d}", "service_code": "pothole", "service_name": name,
            "status": status, "closed_substatus": None, "requested_datetime": t, "updated_datetime": t,
            "closed_datetime": None, "lat": 40.17, "long": -74.97, "address": "1 Main St", "department": "DPW"}


def _setup(fake):
    seen = {}

    def alder(request):
        seen["params"] = dict(request.url.params)
        seen["headers"] = dict(request.headers)
        return httpx.Response(200, json={"sharing": True, "town": "Alder", "requests": [
            _req(1), _req(2, "closed"), _req(3, "in_progress", "Streetlight"), _req(4, days_ago=40)]})
    fake.partner["alder"] = alder
    fake.partner["birchfield"] = lambda r: httpx.Response(403, json={"detail": {"error": "not_shared"}})

    def down(request):
        raise httpx.ReadTimeout("slow")
    fake.partner["dunmore"] = down
    fake.partner["lakemoor"] = lambda r: httpx.Response(401, json={"detail": "bad key"})
    return seen


def test_states_and_counts(client, fake):
    seen = _setup(fake)
    r = client.get("/api/overview")
    assert r.status_code == 200
    b = r.json()
    states = {m["id"]: m["state"] for m in b["members"]}
    assert states == {"alder": "ok", "birchfield": "not_shared", "dunmore": "unavailable",
                      "lakemoor": "misconfigured"}
    assert b["counts"]["total"] == 4
    assert b["counts"]["by_status"] == {"open": 2, "in_progress": 1, "closed": 1}
    assert b["counts"]["by_town"] == {"alder": 4}
    assert b["requests"][0]["url"].startswith("https://alder.example.org/#track/REQ-A-")
    # The key travels as a header, never in the URL (which lands in access logs).
    assert seen["params"]["limit"] == "1000" and "api_key" not in seen["params"]
    assert seen["headers"]["x-api-key"] == "key-alder"
    assert "key-alder" not in r.text


def test_filters(client, fake):
    _setup(fake)
    b = client.get("/api/overview", params={"towns": "alder,birchfield", "status": "open"}).json()
    assert {m["id"] for m in b["members"]} == {"alder", "birchfield"}
    assert b["counts"]["total"] == 2
    b = client.get("/api/overview", params={"category": "Streetlight"}).json()
    assert [r["id"] for r in b["requests"]] == ["REQ-A-0003"]
    since = (datetime.now(timezone.utc) - timedelta(days=10)).date().isoformat()
    b = client.get("/api/overview", params={"from": since}).json()
    assert b["counts"]["total"] == 3
    until = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
    b = client.get("/api/overview", params={"to": until}).json()
    assert [r["id"] for r in b["requests"]] == ["REQ-A-0004"]
    assert client.get("/api/overview", params={"towns": "nowhere"}).status_code == 400
    assert client.get("/api/overview", params={"status": "bogus"}).status_code == 400


def test_partner_cached(client, fake):
    _setup(fake)
    client.get("/api/overview", params={"towns": "alder"})
    n = len(fake.calls)
    client.get("/api/overview", params={"towns": "alder", "status": "closed"})
    assert len(fake.calls) == n


def test_dates_never_reach_the_towns(client, fake):
    """Any from/to is answered from the one cached window: no new call per date."""
    seen = _setup(fake)
    client.get("/api/overview", params={"towns": "alder"})
    window = seen["params"]["since"]
    n = len(fake.calls)
    for days in range(2, 12):
        day = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
        assert client.get("/api/overview", params={"towns": "alder", "from": day}).status_code == 200
        assert client.get("/api/overview", params={"towns": "alder", "to": day}).status_code == 200
    assert len(fake.calls) == n
    assert seen["params"]["since"] == window
    # Earlier than the shared window is clamped to it.
    b = client.get("/api/overview", params={"towns": "alder", "from": "2000-01-01"}).json()
    assert b["from"] == window[:10]


def test_repeated_towns_count_once(client, fake):
    _setup(fake)
    b = client.get("/api/overview", params={"towns": "alder,alder,alder"}).json()
    assert [m["id"] for m in b["members"]] == ["alder"]
    assert b["counts"]["total"] == 4 and len(b["requests"]) == 4


def test_rows_only_from_towns_that_said_yes(client, fake):
    """A state other than ok contributes no rows, whatever it carried."""
    _setup(fake)
    client.hub.pinpoint.partner_cache.clear()
    pp = client.hub.pinpoint
    since = pp.sharing_since()
    pp.partner_cache.put(("birchfield", since), {"state": "misconfigured", "requests": [_req(9)]})
    b = client.get("/api/overview", params={"towns": "birchfield"}).json()
    assert b["counts"]["total"] == 0 and b["members"][0]["state"] == "misconfigured"
