"""Read the "made with AI" marker a photo carries, if it carries one.

AI image tools now label what they make, in two standard places:

  - C2PA Content Credentials: a signed manifest embedded in the file (OpenAI,
    Adobe Firefly, Microsoft, Google and others). Its actions name a
    `digitalSourceType`.
  - IPTC photo metadata in the XMP packet (Google, Meta and phone "AI edit"
    features), which uses the same `digitalSourceType` vocabulary.

Both use IPTC's controlled terms, so one search covers both:

  trainedAlgorithmicMedia               made by a generative model
  compositeWithTrainedAlgorithmicMedia  a photo edited with one

What this is and is not
-----------------------
A marker is a fact about the file: the tool that made it said so. It is
recorded for staff and never blocks a report. Its absence means nothing -- a
screenshot, a re-save or a local model leaves no marker -- so nothing here says
a photo is real. The manifest's signature is not verified: forging an "AI" label
onto a real photo gains nobody anything, and the label is all that is used.

It has to run on the bytes as uploaded. Everything stored is re-encoded without
its metadata (image_redaction.strip_exif), which removes the marker too.
"""
import base64
import binascii
import re
from typing import Optional

# Fixed IPTC vocabulary; matched case-insensitively because writers vary.
_SOURCE_TYPE = re.compile(rb"newscodes/digitalsourcetype/([A-Za-z]{4,48})", re.IGNORECASE)
_MARKERS = {
    b"trainedalgorithmicmedia": "generated",
    b"compositewithtrainedalgorithmicmedia": "edited",
}

# Where the tool's name is, when there is one. In a C2PA manifest the claim is
# CBOR. Current manifests (C2PA 2.x) name it in `claim_generator_info`, a list
# of maps whose first `name` is the product; older ones in `claim_generator`,
# a text string. In XMP it is the CreatorTool attribute or element.
_GENERATOR_INFO = re.compile(rb"claim_generator_info.{0,8}?\x64name([\x60-\x78])", re.DOTALL)
_CLAIM_GENERATOR = re.compile(rb"claim_generator(?!_)([\x60-\x78])")
_CREATOR_TOOL = re.compile(rb"CreatorTool(?:=\"|>)([^\"<]{1,120})")
_PRINTABLE = re.compile(r"[^\w .,()/+-]")


def _cbor_text(data: bytes, start: int) -> Optional[str]:
    """The CBOR text string whose header byte is at `start`, or None."""
    head = data[start]
    if 0x60 <= head <= 0x77:
        length, offset = head - 0x60, start + 1
    elif head == 0x78 and start + 1 < len(data):
        length, offset = data[start + 1], start + 2
    else:
        return None
    return data[offset:offset + length].decode("utf-8", "replace")


def _tool(data: bytes) -> Optional[str]:
    name = None
    for pattern in (_GENERATOR_INFO, _CLAIM_GENERATOR):
        m = pattern.search(data)
        if m:
            name = _cbor_text(data, m.start(1))
            if name:
                break
    if not name:
        m = _CREATOR_TOOL.search(data)
        if m:
            name = m.group(1).decode("utf-8", "replace")
    if not name:
        return None
    # "ChatGPT c2pa-rs/0.33.1": the first word is the product; the rest is the
    # library that wrote the manifest.
    name = _PRINTABLE.sub("", name.split(" c2pa-rs/")[0]).strip()[:60]
    return name or None


def read_marker(raw: bytes) -> Optional[dict]:
    """{"marker": "generated"|"edited", "source": "c2pa"|"xmp", "tool": str|None}, or None."""
    if not raw:
        return None
    found = {_MARKERS.get(m.group(1).lower()) for m in _SOURCE_TYPE.finditer(raw)}
    found.discard(None)
    if not found:
        return None
    return {
        # A file can carry both (generated, then edited): "generated" is the
        # stronger statement and is the one reported.
        "marker": "generated" if "generated" in found else "edited",
        "source": "c2pa" if b"jumb" in raw and b"c2pa" in raw else "xmp",
        "tool": _tool(raw),
    }


def read_marker_from_data_uri(media: Optional[str]) -> Optional[dict]:
    """read_marker for a `data:image/...;base64,` string. Anything else: None."""
    if not isinstance(media, str) or not media.startswith("data:") or "," not in media:
        return None
    header, payload = media.split(",", 1)
    if ";base64" not in header:
        return None
    try:
        return read_marker(base64.b64decode(payload, validate=False))
    except (binascii.Error, ValueError):
        return None


def describe(marker: Optional[dict]) -> str:
    """Staff-facing words for a marker: "AI-generated · ChatGPT"."""
    if not marker:
        return ""
    text = "AI-generated" if marker.get("marker") == "generated" else "Edited with AI"
    return f"{text} · {marker['tool']}" if marker.get("tool") else text
