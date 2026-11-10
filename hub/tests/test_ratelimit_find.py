from app.ratelimit import ClientIP, SlidingWindow
from conftest import submit_body


def test_sliding_window():
    now = [1000.0]
    w = SlidingWindow({"default": (3, 60.0)}, clock=lambda: now[0])
    assert [w.check("default", "a") for _ in range(3)] == [None, None, None]
    assert w.check("default", "a") == 60
    assert w.check("default", "b") is None
    now[0] += 30
    assert w.check("default", "a") == 30
    now[0] += 31
    assert w.check("default", "a") is None


def test_client_ip_trusts_only_proxies():
    c = ClientIP(["172.16.0.0/12"])
    assert c.resolve("172.18.0.5", "198.51.100.7") == "198.51.100.7"
    assert c.resolve("172.18.0.5", "1.2.3.4, 198.51.100.7, 172.18.0.9") == "198.51.100.7"
    assert c.resolve("203.0.113.1", "198.51.100.7") == "203.0.113.1"  # spoof from outside
    assert c.resolve("172.18.0.5", "not-an-ip") == "172.18.0.5"


def test_submit_limit_429(client, fake):
    codes = [client.post("/api/submit", json=submit_body()).status_code for _ in range(7)]
    assert codes[:6] == [201] * 6
    assert codes[6] == 429
    r = client.post("/api/submit", json=submit_body())
    assert int(r.headers["retry-after"]) >= 1


def test_geocode_limit(client):
    codes = [client.get("/api/geocode", params={"q": f"{i} Main St"}).status_code for i in range(31)]
    assert codes[-1] == 429 and 429 not in codes[:30]


def test_xff_spoof_from_untrusted_peer_shares_bucket(client):
    # The test client's peer (203.0.113.9) is not a trusted proxy, so changing
    # X-Forwarded-For must not buy a fresh bucket.
    for i in range(6):
        client.post("/api/submit", json=submit_body(), headers={"x-forwarded-for": f"198.51.100.{i}"})
    r = client.post("/api/submit", json=submit_body(), headers={"x-forwarded-for": "198.51.100.200"})
    assert r.status_code == 429


def test_find_from_index(client):
    r = client.post("/api/submit", json=submit_body())
    srid = r.json()["service_request_id"]
    b = client.get("/api/find", params={"id": srid}).json()
    assert b["found"] and b["member"]["id"] == "alder" and b["track_url"].endswith("#track/" + srid)
    r = client.get("/api/find", params={"id": srid, "redirect": "true"}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("https://alder.example.org/#track/")


def test_find_by_asking_members(client, fake):
    fake.tokens["dunmore"] = {"REQ-20261101-0000BEEF"}
    b = client.get("/api/find", params={"id": "REQ-20261101-0000BEEF"}).json()
    assert b["member"]["id"] == "dunmore"


def test_find_not_found_and_bad_id(client):
    r = client.get("/api/find", params={"id": "REQ-NOPE-0000"})
    assert r.status_code == 404 and r.json()["error"] == "not_found"
    assert client.get("/api/find", params={"id": "../etc/passwd"}).status_code == 400
