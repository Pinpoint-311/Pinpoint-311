"""Whether a table or column from a recent migration exists yet.

Releases are expand-first (see backend/MIN_DB_REVISION): a town is started on
the new image and migrated after, so for a while new code runs on the old
schema. Code that reads something a recent additive migration created asks
here first and behaves as the previous build did until it exists.

The answer is cached per process. Present is cached for good; absent is
re-checked every RECHECK_SECONDS so the feature turns on soon after migrating.
"""
import time
from typing import Dict, Optional, Tuple

from sqlalchemy import inspect

RECHECK_SECONDS = 30.0

_cache: Dict[Tuple[str, Optional[str]], Tuple[bool, float]] = {}


async def has(db, table: str, column: Optional[str] = None) -> bool:
    key = (table, column)
    hit = _cache.get(key)
    now = time.monotonic()
    if hit and (hit[0] or now - hit[1] < RECHECK_SECONDS):
        return hit[0]

    def _look(session) -> bool:
        insp = inspect(session.connection())
        if not insp.has_table(table):
            return False
        return column is None or any(c["name"] == column for c in insp.get_columns(table))

    try:
        present = await db.run_sync(_look)
    except AttributeError:
        # Not a real session (a unit test's stand-in): behave as the previous
        # build did. Not cached, so a real session later still gets asked.
        return False
    _cache[key] = (present, now)
    return present


def reset() -> None:
    _cache.clear()
