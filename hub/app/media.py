"""Photo checks: data URIs whose bytes really are JPEG, PNG or WebP."""
from __future__ import annotations

import base64
import binascii
import re
from typing import List

MAX_PHOTOS = 3
MAX_PHOTO_BYTES = int(2.5 * 1024 * 1024)
# base64 inflates by 4/3; allow the header and a little slack.
MAX_DATA_URI_CHARS = MAX_PHOTO_BYTES * 4 // 3 + 64

_DATA_URI = re.compile(r"^data:(image/(?:jpeg|jpg|png|webp));base64,([A-Za-z0-9+/=\s]+)$")


class MediaError(ValueError):
    pass


def sniff(raw: bytes) -> str | None:
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_photos(items: List[str], max_bytes: int = MAX_PHOTO_BYTES) -> List[str]:
    """Return normalised data URIs, or raise MediaError with a resident-safe message."""
    if len(items) > MAX_PHOTOS:
        raise MediaError(f"Up to {MAX_PHOTOS} photos.")
    limit = f"{max_bytes / (1024 * 1024):g} MB maximum"
    out = []
    for n, item in enumerate(items, start=1):
        if not isinstance(item, str) or len(item) > max_bytes * 4 // 3 + 64:
            raise MediaError(f"Photo {n} is too large ({limit}).")
        m = _DATA_URI.match(item)
        if not m:
            raise MediaError(f"Photo {n} must be a JPEG, PNG or WebP image.")
        try:
            raw = base64.b64decode(re.sub(r"\s+", "", m.group(2)), validate=True)
        except (binascii.Error, ValueError):
            raise MediaError(f"Photo {n} could not be read.")
        if len(raw) > max_bytes:
            raise MediaError(f"Photo {n} is too large ({limit}).")
        kind = sniff(raw)
        if kind is None:
            raise MediaError(f"Photo {n} must be a JPEG, PNG or WebP image.")
        out.append(f"data:{kind};base64,{base64.b64encode(raw).decode('ascii')}")
    return out
