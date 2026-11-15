"""@ tags in internal notes: who is emailed, and who can then open the request."""
import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.api import comments as comments_api
from app.models import RequestAccessGrant
from app.schemas import RequestCommentCreate


class _Row:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _DB:
    """Answers the three selects create_comment makes, in order."""

    def __init__(self, users=(), departments=(), existing=()):
        self.answers = [list(users), list(departments), list(existing)]
        self.added = []

    async def execute(self, query):
        text = str(query)
        if "request_access_grants" in text:
            return _Result(self.answers[2])
        if "FROM departments" in text:
            return _Result(self.answers[1])
        return _Result(self.answers[0])

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = 77

    async def commit(self):
        pass

    async def refresh(self, obj, *a, **k):
        obj.id = obj.id or 77


@pytest.fixture
def queued(monkeypatch):
    calls = []

    async def scoped(db, user, **kw):
        return _Row(id=kw.get("record_id"))

    monkeypatch.setattr(comments_api, "scoped_request", scoped)
    monkeypatch.setattr(comments_api, "enqueue", lambda task, *a, **k: calls.append((task.__name__, a, k)))
    return calls


def _clerk():
    return _Row(id=9, username="clerk", full_name="Pat Clerk", role="staff")


@pytest.mark.asyncio
async def test_tags_grant_access_and_are_emailed(queued):
    db = _DB(users=[_Row(id=3, username="jo")], departments=[_Row(id=4, name="Parks")])
    await comments_api.create_comment(
        5, RequestCommentCreate(content="@Jo Smith @Parks can you look", visibility="internal",
                                mention_user_ids=[3], mention_department_ids=[4]),
        db=db, current_user=_clerk())

    grants = [o for o in db.added if isinstance(o, RequestAccessGrant)]
    assert {(g.user_id, g.department_id) for g in grants} == {(3, None), (None, 4)}
    assert all(g.granted_by == "clerk" and g.service_request_id == 5 for g in grants)

    staff = [c for c in queued if c[0] == "notify_staff_of_activity"]
    assert staff[0][2]["tagged_user_ids"] == [3]
    assert staff[0][2]["tagged_department_ids"] == [4]

    audit = [o for o in db.added if type(o).__name__ == "RequestAuditLog"][0]
    assert audit.extra_data == {"tagged_users": ["jo"], "tagged_departments": ["Parks"]}


@pytest.mark.asyncio
async def test_existing_grant_is_not_duplicated(queued):
    db = _DB(users=[_Row(id=3, username="jo")], existing=[(3, None)])
    await comments_api.create_comment(
        5, RequestCommentCreate(content="@Jo again", visibility="internal", mention_user_ids=[3]),
        db=db, current_user=_clerk())
    assert not [o for o in db.added if isinstance(o, RequestAccessGrant)]


@pytest.mark.asyncio
async def test_tags_on_a_public_reply_are_refused(queued):
    with pytest.raises(HTTPException) as err:
        await comments_api.create_comment(
            5, RequestCommentCreate(content="@Jo hi", visibility="external", mention_user_ids=[3]),
            db=_DB(), current_user=_clerk())
    assert err.value.status_code == 400
    assert queued == []


@pytest.mark.asyncio
async def test_unknown_or_inactive_tag_is_refused(queued):
    with pytest.raises(HTTPException) as err:
        await comments_api.create_comment(
            5, RequestCommentCreate(content="@Gone", visibility="internal", mention_user_ids=[99]),
            db=_DB(users=[]), current_user=_clerk())
    assert err.value.status_code == 400


@pytest.mark.asyncio
async def test_staff_scope_includes_requests_they_were_tagged_on(monkeypatch):
    from app.api.scoping import department_scope_filters
    from app.db import schema_features

    async def present(db, table, column=None):
        return True
    monkeypatch.setattr(schema_features, "has", present)

    class _Depts:
        async def execute(self, q):
            class R:
                def all(self_inner):
                    return [(4,)]
            return R()

    clauses = await department_scope_filters(_Depts(), _Row(id=3, username="jo", role="staff"))
    sql = str(clauses[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "request_access_grants" in sql
    assert "request_access_grants.user_id = 3" in sql
    assert "request_access_grants.department_id IN (4)" in sql


def test_tagged_people_are_emailed_whatever_their_settings():
    """Structural: a tag forces the email, but never to the author."""
    import inspect
    from app.tasks import service_requests

    src = inspect.getsource(service_requests.notify_staff_of_activity)
    assert "is_tagged = staff.id in tagged and not (actor and staff.username == actor)" in src
    assert "send_email = True" in src


@pytest.mark.asyncio
async def test_old_schema_skips_the_tag_clause(tmp_path):
    """Expand-first: before the migration runs, staff scope works as before."""
    from sqlalchemy import Column, Integer, MetaData, Table
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from app.api.scoping import department_scope_filters

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/old.db")
    meta = MetaData()
    Table("user_departments", meta, Column("user_id", Integer), Column("department_id", Integer))
    async with engine.begin() as conn:
        await conn.run_sync(meta.create_all)
    async with AsyncSession(engine) as db:
        clauses = await department_scope_filters(db, _Row(id=3, username="jo", role="staff"))
    assert "request_access_grants" not in str(clauses[0])
    await engine.dispose()
