"""Who is emailed when a staff member comments.

A public reply is for the resident: they are emailed, staff are not. An
internal note is for the people working the request: the assignee and the
department's staff, never the commenter, and never the admins or "whoever
touched it last" as a fallback.
"""
import pytest

from app.api import comments as comments_api
from app.schemas import RequestCommentCreate


class _Row:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _DB:
    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        pass

    async def refresh(self, obj, *a, **k):
        obj.id = 1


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
async def test_public_reply_emails_the_resident_and_no_staff(queued):
    await comments_api.create_comment(
        5, RequestCommentCreate(content="We're on it", visibility="external"),
        db=_DB(), current_user=_clerk())
    names = [c[0] for c in queued]
    assert "send_comment_notification_task" in names
    assert "notify_staff_of_activity" not in names


@pytest.mark.asyncio
async def test_public_reply_queues_the_comment_id_not_its_text(queued):
    """The broker message carries an id; the worker loads the text."""
    await comments_api.create_comment(
        5, RequestCommentCreate(content="We're on it at 12 Elm St", visibility="external"),
        db=_DB(), current_user=_clerk())
    args = [c[1] for c in queued if c[0] == "send_comment_notification_task"][0]
    assert args == (5, "Pat Clerk", 1)
    assert not any("Elm" in str(a) for c in queued for a in c[1])


@pytest.mark.asyncio
async def test_internal_note_goes_to_the_department_and_assignee(queued):
    await comments_api.create_comment(
        5, RequestCommentCreate(content="Needs a second crew", visibility="internal"),
        db=_DB(), current_user=_clerk())
    staff = [c for c in queued if c[0] == "notify_staff_of_activity"]
    assert staff == [("notify_staff_of_activity", (5, "comments"),
                      {"actor": "clerk", "audience": "department",
                       "tagged_user_ids": [], "tagged_department_ids": []})]
    assert "send_comment_notification_task" not in [c[0] for c in queued]


def test_department_audience_has_no_toucher_or_admin_fallback():
    """Structural: the department branch must not reach the fallback tiers."""
    import inspect
    from app.tasks import service_requests

    src = inspect.getsource(service_requests.notify_staff_of_activity)
    dept = src.index('if audience == "department":')
    fallback = src.index("else:", dept)
    branch = src[dept:fallback]
    assert "assigned_to" in branch and "assigned_department_id" in branch
    assert "RequestAuditLog" not in branch and 'role == "admin"' not in branch
