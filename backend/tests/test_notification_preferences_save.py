"""A staff member's notification settings are saved every time, not only once.

The preferences live in a plain JSON column. The handler changed the stored
dict in place and assigned the same object back, which SQLAlchemy does not see
as a change -- so the first save (from no preferences at all) stuck and every
later one silently wrote nothing. The dialog said "saved" and the next visit
showed the old toggles.
"""

import pytest

pytest.importorskip("aiosqlite")
httpx = pytest.importorskip("httpx")
models = pytest.importorskip("app.models")
users_api = pytest.importorskip("app.api.users")

from fastapi import Depends, FastAPI  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from app.core.auth import get_current_staff  # noqa: E402
from app.db.session import get_db  # noqa: E402


@pytest.fixture
async def setup(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'db.sqlite'}")
    async with engine.begin() as conn:
        await conn.run_sync(models.Department.__table__.create)
        await conn.run_sync(models.User.__table__.create)
        for table in models.Base.metadata.sorted_tables:
            if table.name.startswith("user_department"):
                await conn.run_sync(table.create)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as s:
        s.add(models.User(id=1, username="dana", email="dana@town.example", role="staff", is_active=True))
        await s.commit()

    app = FastAPI()
    app.include_router(users_api.router, prefix="/api/users")

    async def _db():
        async with factory() as s:
            yield s

    async def _me(db: AsyncSession = Depends(get_db)):
        return (await db.execute(select(models.User).where(models.User.id == 1))).scalar_one()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_staff] = _me
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    yield client, factory
    await client.aclose()
    await engine.dispose()


async def _stored(factory):
    async with factory() as s:
        user = (await s.execute(select(models.User).where(models.User.id == 1))).scalar_one()
        return dict(user.notification_preferences or {}), user.phone


async def test_every_save_is_kept(setup):
    client, factory = setup
    url = "/api/users/me/notification-preferences"
    r = await client.put(url, json={"email_new_requests": False})
    assert r.status_code == 200
    assert (await _stored(factory))[0]["email_new_requests"] is False

    # The second save is the one that used to vanish.
    r = await client.put(url, json={"email_new_requests": True, "email_comments": False})
    assert r.status_code == 200
    prefs, _ = await _stored(factory)
    assert prefs["email_new_requests"] is True
    assert prefs["email_comments"] is False

    r = await client.get(url)
    assert r.json()["email_comments"] is False


async def test_a_phone_number_can_be_removed(setup):
    client, factory = setup
    url = "/api/users/me/notification-preferences"
    await client.put(url, json={"phone": "609-555-0100"})
    assert (await _stored(factory))[1] == "609-555-0100"
    await client.put(url, json={"phone": None})
    assert (await _stored(factory))[1] is None
    # Not sending it leaves it alone.
    await client.put(url, json={"phone": "609-555-0100"})
    await client.put(url, json={"email_comments": True})
    assert (await _stored(factory))[1] == "609-555-0100"
