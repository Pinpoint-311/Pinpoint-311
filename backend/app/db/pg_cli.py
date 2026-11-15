"""Connection arguments for the libpq command-line tools (pg_dump, pg_restore).

A password in the connection URL is on the tool's command line, where every
process on the host can read it from the process list, and it comes back in
the tool's error output, which the callers log. So the URL handed to the tool
has no password; it goes in PGPASSWORD instead, and stderr is scrubbed of it
before anyone logs it.
"""
import os
from typing import Dict, Optional, Tuple

from sqlalchemy.engine import URL, make_url


def libpq_target(database_url: str) -> Tuple[str, Dict[str, str], Optional[str]]:
    """(url without the password, env for subprocess, the password)."""
    url = make_url(database_url)
    password = url.password
    # Rebuilt rather than url.set(password=None): set() treats None as "leave
    # it as it is", which kept the password in the URL.
    bare = URL.create(url.drivername.split("+", 1)[0], username=url.username, host=url.host,
                      port=url.port, database=url.database,
                      query=url.query).render_as_string(hide_password=False)
    env = dict(os.environ)
    if password:
        env["PGPASSWORD"] = str(password)
    return bare, env, (str(password) if password else None)


def scrub(text, password: Optional[str]) -> str:
    """Tool output with the password taken out, for logging."""
    if isinstance(text, bytes):
        text = text.decode(errors="replace")
    text = text or ""
    if password:
        text = text.replace(password, "***")
    return text
