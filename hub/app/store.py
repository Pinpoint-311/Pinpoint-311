"""The hub's only stored data: which member a reference number belongs to.

No report contents and no personal information: service_request_id, member
id and when it was filed. Enough for "Find my request", nothing more.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Optional, Tuple


class RequestIndex:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS request_index ("
                " service_request_id TEXT PRIMARY KEY,"
                " member TEXT NOT NULL,"
                " created_at TEXT NOT NULL)"
            )

    def add(self, service_request_id: str, member: str) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO request_index (service_request_id, member, created_at) VALUES (?, ?, ?)",
                (service_request_id, member, now),
            )

    def find(self, service_request_id: str) -> Optional[Tuple[str, str]]:
        with self.lock:
            row = self.conn.execute(
                "SELECT member, created_at FROM request_index WHERE service_request_id = ? COLLATE NOCASE",
                (service_request_id,),
            ).fetchone()
        return (row[0], row[1]) if row else None

    def close(self) -> None:
        with self.lock:
            self.conn.close()
