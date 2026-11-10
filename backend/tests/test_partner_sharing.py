"""Partner sharing: a town lists its public reports for a partner it chose.

Two locks, both the town's: the Open311 setting `share_with_partners` and a key
issued with `can_read_shared`. A key that only files reports reads nothing, and
turning sharing off shuts every partner out on its next request. The list is
what the public listing shows, minus anything personal.

Also here: an Open311 POST can carry the resident's language, so a front door
filing on someone's behalf gets them emails they can read.
"""

import types

import pytest

pytest.importorskip("aiosqlite")
httpx = pytest.importorskip("httpx")

from sqlalchemy import select  # noqa: E402

from tests.test_open311_api_keys_and_conformance import (  # noqa: E402
    ADMIN, BASE, GOOD_FORM, NOW, PII_AND_STAFF, SpecSession, _app, _client, _issue_key, _row,
    audit, db_factory, intake,
)
from app.models import Open311ApiKey, Open311Settings  # noqa: E402
from app.services import open311_keys  # noqa: E402

__all__ = ["audit", "db_factory", "intake"]  # fixtures re-used from the Open311 suite


@pytest.fixture
def partner(monkeypatch):
    state = {"key": None, "sharing": False}

    async def fake_authenticate(db, presented):
        return state["key"] if presented == "good-key" else None

    async def fake_settings(db):
        return open311_keys.Open311Config(share_with_partners=state["sharing"])

    async def fake_touch(db, key):
        return None

    monkeypatch.setattr(open311_keys, "authenticate", fake_authenticate)
    monkeypatch.setattr(open311_keys, "read_settings", fake_settings)
    monkeypatch.setattr(open311_keys, "touch", fake_touch)
    open311_keys.reset_limits()
    return state


def _key(can_read=True):
    return types.SimpleNamespace(id=7, name="County front door", can_read_shared=can_read,
                                 rate_limit_per_minute=None)


async def _get(session, params):
    async with _client(_app(db_override=_db_of(session))) as c:
        return await c.get(f"{BASE}/partner/requests", params=params)


def _db_of(session):
    async def _db():
        yield session
    return _db


@pytest.mark.asyncio
async def test_no_key_or_a_bad_key_is_401(partner):
    session = SpecSession([_row(closed_datetime=None)])
    assert (await _get(session, {})).status_code == 401
    assert (await _get(session, {"api_key": "nope"})).status_code == 401


@pytest.mark.asyncio
async def test_a_key_issued_only_to_file_reports_reads_nothing(partner):
    partner.update(key=_key(can_read=False), sharing=True)
    r = await _get(SpecSession([_row()]), {"api_key": "good-key"})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "read_not_permitted"


@pytest.mark.asyncio
async def test_the_towns_switch_off_shuts_every_partner_out(partner):
    partner.update(key=_key(), sharing=False)
    r = await _get(SpecSession([_row()]), {"api_key": "good-key"})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "not_shared"


@pytest.mark.asyncio
async def test_shared_list_has_the_public_fields_and_nothing_personal(partner):
    partner.update(key=_key(), sharing=True)
    session = SpecSession([_row(status="closed", closed_substatus="resolved", closed_datetime=NOW)])
    r = await _get(session, {"api_key": "good-key"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sharing"] is True
    (rec,) = body["requests"]
    assert rec["status"] == "closed" and rec["closed_substatus"] == "resolved"
    assert rec["department"] == "Public Works" and rec["address"] == "12 Main St"
    for needle in PII_AND_STAFF:
        assert needle not in r.text, needle
    assert "description" not in rec and "media_url" not in rec
    # The public listing rule and the 90-day window.
    sql = next(s for s in session.sql if "FROM service_requests" in s)
    assert "deleted_at IS NULL" in sql and "is_public IS" in sql and "SECRETCAT" in sql
    assert "requested_datetime >=" in sql


@pytest.mark.asyncio
async def test_the_key_may_come_in_a_header(partner):
    partner.update(key=_key(), sharing=True)
    async with _client(_app(db_override=_db_of(SpecSession([_row(closed_datetime=None)])))) as c:
        r = await c.get(f"{BASE}/partner/requests", headers={"X-API-Key": "good-key"})
    # (the canned row is still open: no closed_datetime set on it)
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_admin_issues_a_read_key_and_turns_sharing_on_with_an_audit_line(db_factory, audit):
    async with _client(_app(db_factory, admin=ADMIN)) as c:
        r = await c.post(f"{BASE}/admin/keys", json={
            "name": "Mercer front door", "contact_email": "ops@county.example", "can_read_shared": True})
        assert r.status_code == 201 and r.json()["can_read_shared"] is True
        # Off by default; a plain key cannot read.
        assert (await c.get(f"{BASE}/admin/settings")).json()["share_with_partners"] is False
        r = await c.post(f"{BASE}/admin/keys", json={"name": "App", "contact_email": "a@b.example"})
        assert r.json()["can_read_shared"] is False
        r = await c.put(f"{BASE}/admin/settings", json={"share_with_partners": True})
        assert r.status_code == 200 and r.json()["share_with_partners"] is True
    async with db_factory() as s:
        assert (await s.execute(select(Open311Settings))).scalar_one().share_with_partners is True
        reads = [k.can_read_shared for k in (await s.execute(select(Open311ApiKey))).scalars()]
        assert sorted(reads) == [False, True]
    assert any(e["event_type"] == "open311_partner_sharing_changed" for e in audit)


@pytest.mark.asyncio
async def test_a_post_carries_the_residents_language(db_factory, intake):
    key, _ = await _issue_key(db_factory, name="Front door")
    async with _client(_app(db_factory)) as c:
        r = await c.post(f"{BASE}/requests.json", data={**GOOD_FORM, "api_key": key, "preferred_language": "es"})
        assert r.status_code == 201, r.text
        assert intake[-1]["data"].preferred_language == "es"
        r = await c.post(f"{BASE}/requests.json", data={**GOOD_FORM, "api_key": key})
        assert intake[-1]["data"].preferred_language == "en"
        r = await c.post(f"{BASE}/requests.json", data={**GOOD_FORM, "api_key": key,
                                                         "preferred_language": "<script>"})
        assert r.status_code == 400


def test_a_redirect_keeps_its_contacts_on_the_spec_route():
    """A front door filing for a resident has to be able to say who to call."""
    from app.services import open311_format
    detail = {"error": "redirected", "jurisdiction": "NJDOT", "message": "State road",
              "contacts": [{"name": "NJDOT", "phone": "1-800-POTHOLE"}], "road": "Route 1"}
    r = open311_format.error_response("/api/open311/v2/requests.json", 409,
                                      open311_format.detail_text(detail), None,
                                      open311_format.redirect_extra(detail))
    import json
    (item,) = json.loads(r.body)
    assert item["code"] == 409 and item["description"] == "State road"
    assert item["redirect"]["contacts"][0]["phone"] == "1-800-POTHOLE"
    # XML keeps the spec's two fields only.
    x = open311_format.error_response("/api/open311/v2/requests.xml", 409, "State road", None,
                                      open311_format.redirect_extra(detail))
    assert b"contacts" not in x.body
    assert open311_format.redirect_extra({"error": "other"}) is None
