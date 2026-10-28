"""Send the town's own images inside the email instead of linking to them.

Outlook (and others) block pictures loaded from the internet until the reader
trusts the sender: "Some content in this message has been blocked". A message
whose only picture is the town's logo then opens with a broken-image box
where the seal should be, which is the first thing a new staff member sees.
An image carried in the message itself (an inline MIME part referenced by
`cid:`) is not "external content" and is shown straight away -- which is why
well-made transactional mail looks finished before anyone clicks anything.

Only images in the town's own uploads directory are embedded, read from disk
(the worker mounts it), never fetched over the network: no request leaves the
server and an attacker-supplied URL can never be turned into a fetch. Anything
else -- another host, a path that is not a plain file name, a non-image, a
file over MAX_BYTES -- is left as a link, exactly as before.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import List, Tuple

UPLOAD_PREFIX = "/api/uploads/"
MAX_BYTES = 400 * 1024
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}$")
_IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', re.I)
_TYPES = {b"\x89PNG": "png", b"\xff\xd8\xff": "jpeg", b"GIF8": "gif", b"RIFF": "webp"}


def _upload_dir() -> str:
    return os.environ.get("UPLOAD_DIR", "/project/uploads")


def _own_origins() -> Tuple[str, ...]:
    domain = (os.environ.get("DOMAIN") or "").strip().rstrip("/")
    if not domain:
        return ()
    host = domain.split("://", 1)[-1]
    return (f"https://{host}", f"http://{host}")


def _subtype(data: bytes) -> str:
    for magic, subtype in _TYPES.items():
        if data.startswith(magic):
            if subtype == "webp" and data[8:12] != b"WEBP":
                return ""
            return subtype
    return ""


def inline_images(html: str) -> Tuple[str, List[Tuple[str, bytes, str]]]:
    """Return (html with own images as cid: references, [(content_id, bytes, subtype)])."""
    origins = _own_origins()
    parts: List[Tuple[str, bytes, str]] = []
    by_name: dict = {}

    def swap(m: re.Match) -> str:
        src = m.group(2)
        path = src
        for origin in origins:
            if src.startswith(origin + UPLOAD_PREFIX):
                path = src[len(origin):]
                break
        if not path.startswith(UPLOAD_PREFIX):
            return m.group(0)
        name = path[len(UPLOAD_PREFIX):]
        if not _SAFE_NAME.match(name) or ".." in name:
            return m.group(0)
        if name not in by_name:
            full = os.path.join(_upload_dir(), name)
            try:
                if not os.path.isfile(full) or os.path.getsize(full) > MAX_BYTES:
                    return m.group(0)
                with open(full, "rb") as fh:
                    data = fh.read(MAX_BYTES + 1)
            except OSError:
                return m.group(0)
            subtype = _subtype(data)
            if not subtype or len(data) > MAX_BYTES:
                return m.group(0)
            cid = f"img-{hashlib.sha256(data).hexdigest()[:16]}@pinpoint311"
            by_name[name] = cid
            parts.append((cid, data, subtype))
        return f"{m.group(1)}cid:{by_name[name]}{m.group(3)}"

    return _IMG_SRC.sub(swap, html), parts
