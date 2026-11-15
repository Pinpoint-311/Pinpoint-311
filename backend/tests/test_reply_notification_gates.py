"""A staff reply reaches the resident only through the same gates as every
other resident message: email on, not opted out, a real mailbox."""
import types

import pytest

from app.tasks import service_requests as tasks


class _Result:
    def __init__(self, obj):
        self.obj = obj

    def scalar_one_or_none(self):
        return self.obj


class _Session:
    def __init__(self, request):
        self.request = request

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, statement):
        text = str(statement)
        if "FROM system_settings" in text:
            return _Result(None)
        if "FROM request_comments" in text:
            return _Result("We fixed it.")
        return _Result(self.request)


def _request(**kw):
    base = dict(id=1, service_request_id="REQ-1", service_name="Pothole", email="r@example.org",
                phone=None, preferred_language="en", contact_opt_out=False, status="open",
                address="12 Elm St", requested_datetime=None, updated_datetime=None, closed_datetime=None)
    base.update(kw)
    return types.SimpleNamespace(**base)


@pytest.fixture
def sent(monkeypatch):
    calls = []

    async def send(**kw):
        calls.append(kw)

    async def nothing(db):
        return None

    async def portal(db):
        return ""

    monkeypatch.setattr(tasks, "configure_notifications", nothing)
    monkeypatch.setattr(tasks, "_portal_url", portal)
    monkeypatch.setattr(tasks.notification_service, "send_comment_notification_async", send)
    from app.services import capability_switches

    async def on(name):
        return True
    monkeypatch.setattr(capability_switches, "enabled", on)
    return calls


@pytest.mark.parametrize("change,reason", [
    ({"contact_opt_out": True}, "resident opted out"),
    ({"email": "manual-ab12@intake.local"}, "no deliverable contact"),
    ({"email": None}, "no deliverable contact"),
])
def test_a_reply_is_not_sent_past_the_resident_gates(monkeypatch, sent, change, reason):
    monkeypatch.setattr(tasks, "SessionLocal", lambda: _Session(_request(**change)))
    out = tasks.send_comment_notification_task.run(1, "Pat", 7)
    assert out == {"status": "skipped", "reason": reason}
    assert sent == []


def test_a_reply_to_a_reachable_resident_gets_past_the_gates(monkeypatch, sent):
    monkeypatch.setattr(tasks, "SessionLocal", lambda: _Session(_request()))
    out = tasks.send_comment_notification_task.run(1, "Pat", 7)
    assert out.get("status") != "skipped", out
