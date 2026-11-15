"""Database passwords and recipients' addresses stay out of argv and the logs."""
import logging
import subprocess

import pytest

from app.core.sanitize import mask_email
from app.db.pg_cli import libpq_target, scrub

URL = "postgresql+asyncpg://pinpoint:s3cr%40t-pw@db:5432/pinpoint?ssl=require"


def test_libpq_target_moves_the_password_to_the_environment():
    bare, env, password = libpq_target(URL)
    assert password == "s3cr@t-pw"
    assert env["PGPASSWORD"] == "s3cr@t-pw"
    assert "s3cr" not in bare
    assert bare.startswith("postgresql://pinpoint@db:5432/pinpoint")
    assert "ssl=require" in bare


def test_scrub_takes_the_password_out():
    assert scrub(b"FATAL: password s3cr@t-pw rejected", "s3cr@t-pw") == "FATAL: password *** rejected"
    assert scrub(None, "x") == ""


class _Done:
    returncode = 1
    stderr = "pg_dump: error: connection to postgresql://pinpoint:s3cr@t-pw@db failed"


def test_backup_dump_passes_no_password_in_argv_or_log(monkeypatch, tmp_path, caplog):
    from app.services import backup_service

    seen = {}

    def run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw.get("env") or {}
        return _Done()

    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setattr(subprocess, "run", run)
    with caplog.at_level(logging.ERROR):
        assert backup_service.create_database_dump(str(tmp_path / "x.dump")) is False
    assert not any("s3cr" in part for part in seen["cmd"])
    assert seen["env"]["PGPASSWORD"] == "s3cr@t-pw"
    assert "s3cr@t-pw" not in caplog.text
    assert "pg_dump failed" in caplog.text


def test_migrate_backup_passes_no_password_in_argv_or_log(monkeypatch, tmp_path, caplog):
    from app.db import migrate

    calls = []

    class _Proc:
        def __init__(self, cmd, **kw):
            calls.append((cmd, kw.get("env") or {}))
            self.stdout = open(tmp_path / "pipe", "wb")
            self.returncode = 1

        def communicate(self):
            return b"", b"FATAL: password authentication failed: s3cr@t-pw"

    monkeypatch.setenv(migrate.BACKUP_DIR_ENV, str(tmp_path))
    monkeypatch.setattr(subprocess, "Popen", _Proc)
    with caplog.at_level(logging.ERROR):
        assert migrate._backup(migrate.sync_url(URL)) is None
    dump_cmd, env = calls[0]
    assert dump_cmd[0] == "pg_dump"
    assert not any("s3cr" in part for part in dump_cmd)
    assert env["PGPASSWORD"] == "s3cr@t-pw"
    assert "s3cr@t-pw" not in caplog.text


@pytest.mark.parametrize("raw,masked", [
    ("jane.doe@durham.org", "j***@d***.org"),
    ("x@mail.example.co.uk", "x***@m***.uk"),
    ("nodomain", "***"),
    (None, "<none>"),
])
def test_mask_email(raw, masked):
    assert mask_email(raw) == masked


def test_email_logs_carry_no_full_address():
    """Structural: the send paths log the masked form, never the raw `to`."""
    import inspect
    from app.services import notifications
    from app.tasks import service_requests

    src = inspect.getsource(notifications)
    assert "{to}" not in src
    assert "mask_email(to)" in src
    tasks = inspect.getsource(service_requests)
    for raw in ("{request.email}", "{staff.email}", "{admin.email}"):
        assert raw not in tasks
