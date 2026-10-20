"""Audit entries name the item a change touched and what about it changed.

"Updated a service category" forty-one times on the pilot, and
"Added or updated: /api/system/secrets/sync" a hundred and forty-one, could not
answer "who renamed Potholes, and when?". The backstop now snapshots the item
before and after (never reading the request body) and records the difference;
personal and free-text fields record only that they changed.
"""

import os
import tempfile

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("geoalchemy2.types")
pytest.importorskip("aiosqlite")
pytest.importorskip("fastapi.routing")

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app import models  # noqa: E402
from app.services import audit_changes as C  # noqa: E402
from app.services.audit_labels import describe_action  # noqa: E402

TABLES = [models.Department.__table__, models.User.__table__, models.user_departments,
          models.ServiceDefinition.__table__, models.AuditLog.__table__, models.AuditAnchor.__table__]


@pytest.fixture
async def maker():
    with tempfile.TemporaryDirectory() as d:
        engine = create_async_engine(f"sqlite+aiosqlite:///{os.path.join(d, 'a.db')}", poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: models.Base.metadata.create_all(c, tables=TABLES))
        yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        await engine.dispose()


# ------------------------------------------------------------------ matching

def test_the_items_it_can_describe():
    assert C.match("PUT", "/api/services/12") == C.Target(C.SERVICE, "update", 12)
    assert C.match("PATCH", "/api/services/12/toggle") == C.Target(C.SERVICE, "update", 12)
    assert C.match("DELETE", "/api/departments/3") == C.Target(C.DEPARTMENT, "delete", 3)
    assert C.match("POST", "/api/map-layers/polygon") == C.Target(C.MAP_LAYER, "create")
    assert C.match("POST", "/api/system/settings") == C.Target(C.SYSTEM_SETTINGS, "update")
    assert C.match("PUT", "/api/services/reorder") is None
    # Account create and delete are recorded, with names, by their handlers.
    assert C.match("DELETE", "/api/users/4") is None and C.match("POST", "/api/users") is None


def test_lookups_are_not_recorded_and_odd_paths_have_names():
    assert describe_action("POST", "/api/system/secrets/sync") is None
    assert describe_action("POST", "/api/road-check") is None
    assert describe_action("POST", "/api/roads/config-check") is None
    assert describe_action("POST", "/api/setup/backup-key") == "Saved the backup encryption key"
    assert describe_action("POST", "/api/gis/township-boundary") == "Changed the town boundary"


# ------------------------------------------------------------------ the diff

async def test_a_renamed_category_reads_as_a_rename(maker):
    async with maker() as db:
        roads = models.Department(name="Roads")
        works = models.Department(name="Public Works")
        db.add_all([roads, works])
        await db.flush()
        svc = models.ServiceDefinition(service_code="pothole", service_name="Potholes", description="old",
                                       is_active=True, assigned_department_id=works.id)
        db.add(svc)
        await db.commit()
        before = await C.snapshot(db, C.SERVICE, svc.id)
        svc.service_name = "Pothole"
        svc.description = "a resident's words"
        svc.assigned_department_id = roads.id
        await db.commit()
        after = await C.snapshot(db, C.SERVICE, svc.id)
    lines = C.describe_changes(C.SERVICE, before, after)
    assert "Name: Potholes → Pothole" in lines
    assert "Department: Public Works → Roads" in lines
    assert "Description changed" in lines
    assert not any("resident's words" in x for x in lines)        # free text: only that it changed
    assert C.headline(C.Target(C.SERVICE, "update", svc.id), after["__name"]) == "Updated service category “Pothole”"


async def test_a_staff_members_contact_details_are_never_in_the_log(maker):
    async with maker() as db:
        u = models.User(username="jsmith", email="j@town.example", full_name="Jo Smith", role="staff", is_active=True)
        db.add(u)
        await db.commit()
        before = await C.snapshot(db, C.STAFF_ACCOUNT, u.id)
        u.email, u.full_name, u.role = "jo@town.example", "Jo Smyth", "admin"
        await db.commit()
        after = await C.snapshot(db, C.STAFF_ACCOUNT, u.id)
    lines = C.describe_changes(C.STAFF_ACCOUNT, before, after)
    assert "Role: staff → admin" in lines and "Email changed" in lines and "Name changed" in lines
    blob = repr(lines) + repr(before) + repr(after)
    assert "town.example" not in blob and "Smyth" not in blob


def test_module_switches_say_which_one_turned_on():
    before = {"modules": {"research_portal": False, "platform_feedback": True}}
    after = {"modules": {"research_portal": True, "platform_feedback": True}}
    assert C.describe_changes(C.SYSTEM_SETTINGS, before, after) == ["Feature modules: Research portal Off → On"]


# ------------------------------------------------------------------ end to end

async def test_the_backstop_records_the_item_and_the_change(maker, monkeypatch):
    """Through the real middleware: an edit, then a delete."""
    import httpx
    from fastapi import FastAPI
    import app.main as main
    from app.db import session as db_session

    monkeypatch.setattr(db_session, "SessionLocal", maker)
    monkeypatch.setattr(main, "_actor_from_request", lambda request: "boss")

    async with maker() as db:
        svc = models.ServiceDefinition(service_code="graffiti", service_name="Grafitti", is_active=True)
        db.add(svc)
        await db.commit()
        sid = svc.id

    api = FastAPI()
    api.add_middleware(main.AdminActionAuditMiddleware)

    @api.put("/api/services/{service_id}")
    async def rename(service_id: int):
        async with maker() as db:
            row = (await db.execute(select(models.ServiceDefinition).where(models.ServiceDefinition.id == service_id))).scalar_one()
            row.service_name = "Graffiti"
            await db.commit()
        return {"id": service_id}

    @api.delete("/api/services/{service_id}", status_code=204)
    async def remove(service_id: int):
        async with maker() as db:
            await db.execute(text("DELETE FROM service_definitions WHERE id = :i"), {"i": service_id})
            await db.commit()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://t") as client:
        assert (await client.put(f"/api/services/{sid}")).json() == {"id": sid}
        assert (await client.delete(f"/api/services/{sid}")).status_code == 204

    async with maker() as db:
        rows = (await db.execute(select(models.AuditLog).order_by(models.AuditLog.id))).scalars().all()
    edit, gone = rows[-2].details, rows[-1].details
    assert edit["action"] == "Updated service category “Graffiti”"
    assert edit["changes"] == ["Name: Grafitti → Graffiti"]
    assert edit["target"] == {"type": "service_category", "id": sid, "name": "Graffiti"}
    assert gone["action"] == "Deleted service category “Graffiti”"
