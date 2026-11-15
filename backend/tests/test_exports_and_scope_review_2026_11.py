"""Review fixes, 2026-11: staff scope on the heatmap and analytics chat, the
anchor's entry count, research row pseudonyms and asset attributes, CSV
injection on every export, and the secrets endpoint's response."""
import asyncio
import csv
import io
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.api import audit, research, system
from app.core import csv_safe
from app.models import ServiceRequest

APP = Path(__file__).resolve().parents[1] / "app"


def _sql(query):
    return str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


# ---- CSV injection ---------------------------------------------------------

@pytest.mark.parametrize("cell", ["=1+1", "+cmd|' /C calc'!A0", "-2+3", "@SUM(A1)", "\t=x", "\r=x"])
def test_formula_cells_are_neutralised(cell):
    assert csv_safe.safe_cell(cell) == "'" + cell


@pytest.mark.parametrize("cell", ["-74.1234", "+1", "40", "1e-5", "Route 72", "", None, 3, -4.5])
def test_plain_values_are_left_alone(cell):
    assert csv_safe.safe_cell(cell) == cell


def test_both_writers_escape():
    out = io.StringIO()
    csv_safe.writer(out).writerow(["=HYPERLINK(\"x\")", "-74.5", 7])
    w = csv_safe.DictWriter(out, fieldnames=["a", "b"])
    w.writerow({"a": "@x", "b": "ok"})
    rows = list(csv.reader(io.StringIO(out.getvalue())))
    assert rows == [["'=HYPERLINK(\"x\")", "-74.5", "7"], ["'@x", "ok"]]


def test_no_export_uses_the_bare_csv_writer():
    """Every CSV writer goes through csv_safe, so a new export cannot forget."""
    offenders = []
    for path in APP.rglob("*.py"):
        if path.name == "csv_safe.py":
            continue
        if re.search(r"\bcsv\.(writer|DictWriter)\(", path.read_text()):
            offenders.append(str(path.relative_to(APP)))
    assert offenders == []


# ---- Research export ---------------------------------------------------------

def _request(**kw):
    r = ServiceRequest()
    r.id = 1
    r.service_request_id = "REQ-2026-0001"
    r.service_code = "pothole"
    r.service_name = "Pothole"
    r.status = "open"
    r.lat, r.long = 40.0, -74.0
    r.address = "12 Main St"
    r.description = "big hole"
    r.media_urls = []
    r.comments = []
    r.audit_logs = []
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def test_research_row_carries_a_pseudonym_not_the_tracking_number():
    key = research.export_pseudonym_key()
    a = research.build_dataset_row(_request(), {}, "fuzzed", pseudonym_key=key)
    b = research.build_dataset_row(_request(), {}, "fuzzed", pseudonym_key=key)
    other = research.build_dataset_row(_request(), {}, "fuzzed",
                                       pseudonym_key=research.export_pseudonym_key())
    assert "REQ-2026-0001" not in json.dumps(a, default=str)
    assert a["request_id"] == b["request_id"]          # stable within one export
    assert a["request_id"] != other["request_id"]      # unlinkable across exports


def test_staff_export_keeps_the_real_id():
    row = research.build_dataset_row(_request(), {}, "exact", operational=True)
    assert row["request_id"] == "REQ-2026-0001"


def test_asset_attributes_are_descriptive_only():
    asset = {"properties": {
        "material": "PVC", "Install Year": 1998, "condition": "fair",
        "asset_id": "H-12", "OBJECTID": 5, "parcel_id": "12-3-4", "PIN": "77",
        "owner": "J Smith", "owner_name": "J Smith", "address": "1 Elm St",
        "site_address": "1 Elm St", "globalid": "{abc}", "_internal": 1,
        "notes": "behind the blue house",
    }}
    out = json.loads(research.get_matched_asset_attributes(asset))
    assert out == {"material": "PVC", "Install Year": 1998, "condition": "fair"}


# ---- Anchors -----------------------------------------------------------------

class _Res:
    def __init__(self, value):
        self.value = value

    def scalars(self):
        return self

    def all(self):
        return self.value

    def scalar(self):
        return self.value


class _Seq:
    def __init__(self, *answers):
        self.answers = list(answers)

    async def execute(self, _q):
        return _Res(self.answers.pop(0))


def _anchor(count):
    return SimpleNamespace(id=1, created_at=None, head_hash="h1", entry_count=count,
                           auth_head_id=None, auth_head_hash=None,
                           auth_entry_count=None, auth_legacy_count=None)


def test_anchor_count_matches():
    # anchors, live head, live count, anchored row id, hashed rows up to it
    out = asyncio.run(audit.list_audit_anchors(limit=20, db=_Seq([_anchor(10)], "h2", 12, 40, 10), _=None))
    assert out["entry_count_matches_latest_anchor"] is True
    assert out["live_entry_count"] == 12


def test_rows_deleted_under_the_anchor_are_a_mismatch():
    out = asyncio.run(audit.list_audit_anchors(limit=20, db=_Seq([_anchor(10)], "h1", 9, 40, 9), _=None))
    assert out["head_matches_latest_anchor"] is True
    assert out["entry_count_matches_latest_anchor"] is False


def test_missing_anchored_head_is_a_mismatch():
    out = asyncio.run(audit.list_audit_anchors(limit=20, db=_Seq([_anchor(10)], "h9", 9, None), _=None))
    assert out["entry_count_matches_latest_anchor"] is False


# ---- Staff scope -------------------------------------------------------------

@pytest.fixture
def scoped(monkeypatch):
    from app.api import scoping

    async def scope(db, user):
        if user.role == "admin":
            return ()
        return (ServiceRequest.assigned_department_id == 4,)
    monkeypatch.setattr(scoping, "department_scope_filters", scope)


class _Capture:
    def __init__(self, stop_after=None):
        self.queries = []
        self.stop_after = stop_after

    async def execute(self, q):
        self.queries.append(q)
        if self.stop_after and len(self.queries) >= self.stop_after:
            raise _Stop()

        class R:
            def all(self):
                return []

            def scalar_one_or_none(self):
                return None
        return R()


class _Stop(Exception):
    pass


def test_heatmap_is_scoped_for_staff_and_not_cached(scoped, monkeypatch):
    class Redis:
        def __init__(self):
            self.calls = 0

        async def get(self, *_):
            self.calls += 1

        async def setex(self, *_):
            self.calls += 1

    redis = Redis()
    monkeypatch.setattr(system, "redis_client", redis)

    async def identity(db):
        return True
    monkeypatch.setattr(system, "_reporter_identity_available", identity)

    db = _Capture()
    asyncio.run(system.get_heatmap_data(db=db, current_user=SimpleNamespace(id=3, role="staff")))
    assert "assigned_department_id = 4" in _sql(db.queries[-1])
    assert redis.calls == 0

    db = _Capture()
    asyncio.run(system.get_heatmap_data(db=db, current_user=SimpleNamespace(id=1, role="admin")))
    assert "assigned_department_id" not in _sql(db.queries[-1])
    assert redis.calls == 2


def test_analytics_chat_reads_only_the_staffers_requests(scoped, monkeypatch):
    from app.services import capability_switches

    async def on(_name):
        return True
    monkeypatch.setattr(capability_switches, "enabled", on)

    chat = getattr(system.analytics_chat, "__wrapped__", system.analytics_chat)
    db = _Capture(stop_after=2)  # settings, then the requests
    with pytest.raises(_Stop):
        asyncio.run(chat(request=None, body=SimpleNamespace(message="hi", history=[]),
                         db=db, current_user=SimpleNamespace(id=3, role="staff")))
    sql = _sql(db.queries[1])
    assert "FROM service_requests" in sql and "assigned_department_id = 4" in sql


# ---- Secrets -----------------------------------------------------------------

def test_saving_a_secret_does_not_echo_it(monkeypatch):
    from app.schemas import SecretCreate, SecretResponse

    class Result:
        def scalar_one_or_none(self):
            return None

    class DB:
        async def execute(self, _q):
            return Result()

        def add(self, obj):
            obj.id = 1

        async def commit(self):
            pass

        async def refresh(self, _obj):
            pass

    class Background:
        def add_task(self, *a, **kw):
            pass

    async def noop(*a, **kw):
        return True

    from app.services import host_secrets
    monkeypatch.setattr(system, "_require_a_secret_store", lambda: None)
    monkeypatch.setattr("app.services.secret_manager.set_secret", noop)
    monkeypatch.setattr("app.services.secret_manager.clear_cache", lambda **k: None)
    monkeypatch.setattr("app.services.admin_audit.record_admin_action", noop)
    monkeypatch.setattr(host_secrets, "forget", noop)

    out = asyncio.run(system.create_or_update_secret(
        SecretCreate(key_name="SMTP_PASSWORD", key_value="hunter2-very-secret"),
        background=Background(), db=DB(), _=None))
    assert out.get("key_value") is None
    assert "hunter2" not in json.dumps(out, default=str)
    assert SecretResponse.model_validate(out).key_value is None
