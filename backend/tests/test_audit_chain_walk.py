"""The request audit-log verifier walks the chain, not just each row's hash.

Recomputing each row's HMAC catches an edited row but not a removed one, and
not a row whose hash was blanked to step outside the chain. The chain is
table-wide (every row links to the row written before it, whatever request it
belongs to), so the walk compares each entry with its predecessor by id.
"""
import os
import tempfile
import types
from datetime import datetime

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("geoalchemy2.types")
pytest.importorskip("aiosqlite")

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.api import open311  # noqa: E402
from app.models import Base, RequestAuditLog, compute_request_audit_hash_legacy  # noqa: E402

STAFF = types.SimpleNamespace(id=1, username="clerk", role="admin")


@pytest.fixture
async def maker(monkeypatch):
    async def scoped(db, user, **kw):
        return types.SimpleNamespace(id=1)
    monkeypatch.setattr(open311, "scoped_request", scoped)
    with tempfile.TemporaryDirectory() as d:
        engine = create_async_engine(f"sqlite+aiosqlite:///{os.path.join(d, 'a.db')}", poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[RequestAuditLog.__table__]))
        yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        await engine.dispose()


async def _write(maker, request_ids):
    """One committed row per id, so ids follow chain order."""
    ids = []
    for rid in request_ids:
        async with maker() as db:
            # Naive: SQLite drops the zone, and the hash covers created_at.
            row = RequestAuditLog(service_request_id=rid, action="status_change",
                                  new_value="open", actor_type="staff", actor_name="clerk",
                                  created_at=datetime(2026, 1, 1, 0, 0, len(ids)))
            db.add(row)
            await db.commit()
            ids.append(row.id)
    return ids


async def _verify(maker):
    async with maker() as db:
        return await open311.verify_audit_log(request_id="REQ-1", db=db, current_user=STAFF)


@pytest.mark.asyncio
async def test_interleaved_requests_verify(maker):
    """Request 1's rows link to request 2's rows in between; that is the chain."""
    await _write(maker, [1, 2, 1, 2, 2, 1])
    body = await _verify(maker)
    assert body["intact"] is True
    assert body["tampered_entry_ids"] == [] and body["concurrent_link_entry_ids"] == []
    assert body["verified_entries"] == 3


@pytest.mark.asyncio
async def test_a_removed_row_breaks_the_next_link(maker):
    ids = await _write(maker, [1, 1, 1])
    async with maker() as db:
        await db.execute(text("DELETE FROM request_audit_logs WHERE id = :i"), {"i": ids[1]})
        await db.commit()
    body = await _verify(maker)
    assert body["intact"] is False
    assert body["tampered_entry_ids"] == [ids[2]]


@pytest.mark.asyncio
async def test_a_removed_row_of_another_request_is_seen(maker):
    ids = await _write(maker, [1, 2, 1])
    async with maker() as db:
        await db.execute(text("DELETE FROM request_audit_logs WHERE id = :i"), {"i": ids[1]})
        await db.commit()
    assert (await _verify(maker))["tampered_entry_ids"] == [ids[2]]


@pytest.mark.asyncio
async def test_a_blanked_hash_after_the_first_hashed_row_is_tampering(maker):
    ids = await _write(maker, [1, 1])
    async with maker() as db:
        await db.execute(text("UPDATE request_audit_logs SET entry_hash = NULL WHERE id = :i"),
                         {"i": ids[1]})
        await db.commit()
    body = await _verify(maker)
    assert body["intact"] is False and ids[1] in body["tampered_entry_ids"]


@pytest.mark.asyncio
async def test_unhashed_rows_before_the_chain_are_legacy(maker):
    async with maker() as db:
        await db.execute(text(
            "INSERT INTO request_audit_logs (id, service_request_id, action, actor_type, created_at) "
            "VALUES (1, 1, 'submitted', 'resident', '2024-01-01 00:00:00')"))
        await db.commit()
    await _write(maker, [1])
    body = await _verify(maker)
    assert body["intact"] is True and body["legacy_unhashed"] == 1


@pytest.mark.asyncio
async def test_legacy_scheme_rows_are_accepted_and_named(maker):
    ids = await _write(maker, [1, 1])
    async with maker() as db:
        row = await db.get(RequestAuditLog, ids[1])
        legacy = compute_request_audit_hash_legacy(row, row.previous_hash)
        await db.execute(text("UPDATE request_audit_logs SET entry_hash = :h WHERE id = :i"),
                         {"h": legacy, "i": ids[1]})
        await db.commit()
    body = await _verify(maker)
    assert body["intact"] is True
    assert body["legacy_scheme_entries"] == 1 and body["legacy_scheme_entry_ids"] == [ids[1]]


@pytest.mark.asyncio
async def test_two_writers_on_one_predecessor_are_reported_not_tampered(maker):
    """Before the chain lock, two transactions could both link to one row."""
    from app.models import compute_request_audit_hash
    a, b, c = await _write(maker, [1, 1, 1])
    async with maker() as db:
        first = await db.get(RequestAuditLog, a)
        row = await db.get(RequestAuditLog, c)
        resealed = compute_request_audit_hash(row, first.entry_hash)
        await db.execute(text("UPDATE request_audit_logs SET previous_hash = :p, entry_hash = :h "
                              "WHERE id = :i"), {"p": first.entry_hash, "h": resealed, "i": c})
        await db.commit()
    body = await _verify(maker)
    assert body["intact"] is True
    assert body["concurrent_link_entry_ids"] == [c]
