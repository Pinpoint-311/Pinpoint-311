"""Held photos keep their AI caption once published, and the public timeline's
completion message is the one retention can scrub."""
import base64
import io
import types

import pytest
from PIL import Image

from app.api import open311
from app.models import RequestAuditLog

IPTC = b"http://cv.iptc.org/newscodes/digitalsourcetype/"
STAFF = types.SimpleNamespace(id=1, username="clerk", role="staff")


def _marked_data_uri() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (120, 90, 60)).save(buf, "JPEG")
    jpeg = buf.getvalue()
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description'
           b' Iptc4xmpExt:DigitalSourceType="' + IPTC + b'trainedAlgorithmicMedia"/>'
           b'</rdf:RDF></x:xmpmeta>')
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    segment = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    raw = jpeg[:2] + segment + jpeg[2:]
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode()


class _DB:
    def __init__(self):
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        pass

    async def refresh(self, *a, **k):
        pass


@pytest.fixture
def held(monkeypatch):
    sr = types.SimpleNamespace(id=5, media_urls=["data:image/jpeg;base64,AAAA"],
                               media_pending_review=[{"media": _marked_data_uri(), "reason": "error"}],
                               assigned_department_id=None)

    async def scoped(db, user, **kw):
        return sr

    async def decorate(db, request):
        pass

    monkeypatch.setattr(open311, "scoped_request", scoped)
    monkeypatch.setattr(open311, "_decorate_detail", decorate)
    return sr


@pytest.mark.asyncio
async def test_released_photo_marker_gets_its_new_position(held):
    db = _DB()
    await open311.review_withheld_photo("REQ-1", 0, release=True, db=db, current_user=STAFF)
    assert len(held.media_urls) == 2
    audit = [o for o in db.added if isinstance(o, RequestAuditLog)][0]
    markers = audit.extra_data["photo_ai_markers"]
    assert len(markers) == 1
    assert markers[0]["photo"] == 2 and markers[0]["marker"] == "generated"


@pytest.mark.asyncio
async def test_discarded_photo_records_no_marker(held):
    db = _DB()
    await open311.review_withheld_photo("REQ-1", 0, release=False, db=db, current_user=STAFF)
    audit = [o for o in db.added if isinstance(o, RequestAuditLog)][0]
    assert audit.extra_data is None


def test_a_photo_past_the_cap_gets_no_position():
    assert open311._released_photo_markers(_marked_data_uri(), 4) == []
    assert open311._released_photo_markers("https://example.org/a.jpg", 1) == []


# --------------------------------------------------------------------------
# public timeline: completion_message comes from the request


def _closed(message):
    return types.SimpleNamespace(action="status_change",
                                 extra_data={"substatus": "resolved", "completion_message": message})


def test_public_extra_uses_the_requests_current_message():
    assert open311._public_audit_extra(_closed("Filled the pothole outside 12 Elm St"), "Filled") == {
        "substatus": "resolved", "completion_message": "Filled"}


def test_scrubbed_message_is_not_served_from_the_audit_row():
    assert open311._public_audit_extra(_closed("Thanks Maria, 12 Elm St"), None) == {"substatus": "resolved"}


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def scalar_one_or_none(self):
        return self.rows[0] if self.rows else None

    def scalars(self):
        return self

    def all(self):
        return self.rows


@pytest.mark.asyncio
async def test_public_audit_log_reads_the_request(monkeypatch):
    request = types.SimpleNamespace(id=5, completion_message=None)
    entry = types.SimpleNamespace(id=1, action="status_change", old_value="open", new_value="closed",
                                  actor_type="staff", actor_name="clerk", created_at=None,
                                  extra_data={"completion_message": "Thanks Maria"})
    answers = [[request], [entry]]

    class DB:
        async def execute(self, q):
            return _Result(answers.pop(0))

    out = await open311.get_public_audit_log("REQ-1", db=DB())
    assert out[0]["extra_data"] is None
    assert out[0]["actor_name"] == "Staff"
