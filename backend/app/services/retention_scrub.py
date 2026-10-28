"""What a retention run removes, and what it is honest to call that.

Two things were wrong with the old behaviour beyond the AI leak.

The list was fixed in code. A town's retention obligations are set by its own
counsel and its state's records law, and this decided for them: names, email,
phone, description, staff notes and photos, always, with no say. A town that
must keep descriptions for a public-records index had no way to say so, and one
that must also remove resident comments had no way to ask.

And it was called anonymisation. Anonymising means removing what ties data to a
person. Blanking the description of a pothole report is not that -- it is
redaction, and the two are not interchangeable words when the difference is
what a town tells a judge. The mode is `redact` now; `anonymize` is still
accepted on the way in, because it is written in databases that already exist.

Pure, and free of SQLAlchemy, so CI runs it. The comment tables are handled by
the caller, which needs a session; everything decidable without one is here.
"""

from typing import Any, Dict, Iterable, List, Optional, Set

# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

REDACT = "redact"
PURGE = "purge"

# Hard deletion is gone, and this is why.
#
# `delete` called `db.delete(record)` while `request_audit_logs` and
# `request_comments` hold NOT NULL foreign keys back to it with no cascade, so
# SQLAlchemy tried to disown the children and the flush failed -- on every
# record, because submitting one writes an audit entry. Each failure was caught
# per record and the run reported success with nothing archived. A town on a
# delete policy was told retention was running and nothing was ever removed.
#
# Making it succeed meant deleting the audit rows, and those are a hash chain
# the compliance page advertises as tamper-evident. Removing rows from the
# middle makes the verify endpoint report tampering -- correctly -- for a
# deletion that was entirely legitimate.
#
# So the strongest mode clears every field instead. The row survives as a shell
# that still counts in statistics, the personal data is gone, and the audit
# chain stays whole and honest.
MODES = (REDACT, PURGE)

# What towns already have stored. Read, never written.
LEGACY_MODES = {"anonymize": REDACT, "delete": PURGE}


def normalise_mode(mode: Optional[str]) -> str:
    """Accept what is in the database, return what things are now called."""
    if not mode:
        return REDACT
    mode = str(mode).strip().lower()
    return LEGACY_MODES.get(mode, mode)


# ---------------------------------------------------------------------------
# The catalog
# ---------------------------------------------------------------------------
#
# Nothing is pre-ticked, and that is the whole point of the list.
#
# Seven of these used to arrive selected, because they were what the old
# hard-coded list removed. Inherited that way they were never anybody's
# decision -- and the decision they stood in for is which of a resident's
# details this town destroys, permanently, on a schedule. A default that
# destroys is not a convenience.
#
# The town ticks what its own records schedule says to remove. Until it ticks
# something, retention does not run at all; see retention_config.

SCRUB_FIELDS: List[Dict[str, Any]] = [
    {
        "id": "name",
        "label": "Reporter's name",
        "detail": "Replaced with [ARCHIVED]. The request no longer shows up "
                  "when staff search a resident's name.",
    },
    {
        "id": "email",
        "label": "Reporter's email address",
        "detail": "Replaced with a placeholder that cannot receive mail. The "
                  "request no longer shows up in that resident's history.",
    },
    {
        "id": "phone",
        "label": "Reporter's phone number",
        "detail": "Removed.",
    },
    {
        "id": "description",
        "label": "What the resident wrote",
        "detail": "The free-text description. Residents often put names, phone "
                  "numbers and neighbors' details in here.",
    },
    {
        "id": "custom_fields",
        "label": "Answers to the town's own questions",
        "detail": "What residents typed into this town's follow-up questions. "
                  "Free text, so it can hold names and phone numbers too.",
    },
    {
        "id": "staff_notes",
        "label": "Internal staff notes",
        "detail": "Notes staff added to the request.",
    },
    {
        "id": "media",
        "label": "Photos",
        # Two things were wrong with what this used to say -- "Photo links are
        # cleared. The files themselves are removed by the storage cleanup that
        # follows."
        #
        # There is no storage cleanup and there never was: nothing anywhere
        # deleted from UPLOAD_DIR, so a town told its photos were gone still had
        # every one of them on disk, served by the unauthenticated
        # /api/uploads static mount to anyone who had ever seen the URL. That is
        # a promise a town may have relied on to answer a records request.
        #
        # And `completion_photo_url` was not in this catalog at all -- not under
        # media, not anywhere -- so even a full PURGE, which selects every field
        # in this list, left the staff completion photo both stored and
        # reachable. That photo is taken at the resident's address.
        #
        # Both are fixed: apply_scrub clears both columns, and the caller (which
        # has the filesystem, and which this module deliberately does not)
        # deletes the files named by upload_filenames().
        "detail": "The resident's photos, any held back for review, and the "
                  "staff completion photo. The files are deleted from disk.",
    },
    {
        "id": "ai_analysis",
        "label": "AI analysis and summary",
        "detail": "The model's writing about the report, which quotes it. The "
                  "category and priority score are kept so the record still counts.",
    },
    {
        "id": "comments",
        "label": "Comments on the request",
        "detail": "Both resident and staff comments.",
    },
    {
        # Was in no field at all: what staff wrote to the resident when closing
        # the request ("we patched the hole outside 12 Elm St, thanks Maria")
        # outlived every other field, even a purge.
        "id": "closing_message",
        "label": "Closing message to the resident",
        "detail": "What staff wrote to the resident when they closed the request.",
    },
    {
        "id": "address",
        "label": "Street address",
        "detail": "The address text. The map pin is a separate choice below.",
    },
    {
        "id": "coordinates",
        "label": "Map location",
        "detail": "Removes the pin, the parcel or zone it was in, and the "
                  "nearby assets and facilities recorded with it. The request "
                  "disappears from maps and from anything counted by area.",
    },
]

FIELD_IDS: Set[str] = {f["id"] for f in SCRUB_FIELDS}
FIELD_IDS_ORDERED: List[str] = [f["id"] for f in SCRUB_FIELDS]

# Keys in `ai_analysis` that hold no resident text.
#
# An allow-list rather than a list of things to strip, because the failure
# directions are not symmetric: a new key nobody remembers to add here is
# dropped from an archived record, which costs a statistic. A new key nobody
# remembers to add to a strip-list is retained forever, which is the thing the
# retention policy exists to prevent.
AI_ANALYSIS_KEEP = frozenset({
    "priority_score",
    "quantitative_metrics",
    "recommended_response_time",
})


def normalise_fields(fields: Optional[Iterable[str]]) -> List[str]:
    """Validate a stored or submitted selection.

    `None` means "never configured" and returns nothing, because there is
    nothing to return: the list of things a run destroys is the town's to write
    and there is no version of it we can supply. It used to fall back to a set
    of seven, which is how towns ended up with a destruction policy nobody
    chose. Callers read an empty result as "not configured yet" and decline to
    run -- see retention_config -- rather than as "redact nothing".
    """
    if fields is None:
        return []
    return [f for f in dict.fromkeys(fields) if f in FIELD_IDS]


# Photos uploaded through POST /api/system/upload are stored as a uuid4 hex
# name plus an extension and served at this prefix by the static mount.
UPLOAD_URL_PREFIX = "/api/uploads/"


def upload_filenames(record: Any) -> List[str]:
    """The locally-stored photo files this record points at.

    Names only, never paths: the caller joins them onto UPLOAD_DIR, and anything
    carrying a separator or a `..` is dropped here rather than trusted there. A
    retention run must not be able to unlink outside the upload directory
    because a URL in the database said so.

    Base64 data URIs and links to somebody else's host are skipped -- there is
    no local file to delete, and the first is removed by clearing the column.

    Pure and string-only, so it is tested without a filesystem; the deletion
    itself lives in retention_service, which is the layer that has one.
    """
    import os

    candidates: List[str] = []
    media = getattr(record, "media_urls", None)
    if isinstance(media, (list, tuple)):
        candidates.extend(u for u in media if isinstance(u, str))
    completion = getattr(record, "completion_photo_url", None)
    if isinstance(completion, str):
        candidates.append(completion)
    pending = getattr(record, "media_pending_review", None)
    if isinstance(pending, (list, tuple)):
        candidates.extend(p.get("media") for p in pending
                          if isinstance(p, dict) and isinstance(p.get("media"), str))

    names: List[str] = []
    for url in candidates:
        value = url.split("?", 1)[0].split("#", 1)[0]
        if UPLOAD_URL_PREFIX not in value:
            continue
        name = value.rsplit(UPLOAD_URL_PREFIX, 1)[1]
        # Must be a bare filename. os.path.basename would *make* it one, which
        # is the wrong instinct: a URL that does not look like ours is a URL we
        # do not understand, and guessing at a path to delete is not a thing to
        # do on somebody's records.
        if not name or name != os.path.basename(name) or name in (".", ".."):
            continue
        if name not in names:
            names.append(name)
    return names


# Parts of ai_analysis worked out from where the report is. Removed with the
# map location even when the town keeps the AI analysis itself: "School: Elm
# Street Elementary (40m)" puts the pin back on the map.
LOCATION_CONTEXT_KEYS = ("critical_infrastructure", "is_school_zone", "nearby_outages",
                         "similar_reports", "nearby_similar", "nearby_similar_ids")


def scrub_location_context(record: Any) -> None:
    analysis = getattr(record, "ai_analysis", None)
    if not isinstance(analysis, dict):
        return
    analysis = dict(analysis)
    analysis.pop("similar_reports", None)
    context = analysis.get("context")
    if isinstance(context, dict):
        analysis["context"] = {k: v for k, v in context.items() if k not in LOCATION_CONTEXT_KEYS}
    record.ai_analysis = analysis


def scrub_ai_analysis(record: Any) -> None:
    """Take the model's writing about a report out with the report.

    The summary is the description in different words, and where a resident put
    their name or a phone number in the description the model repeated it.
    `priority_justification` and `qualitative_analysis` quote the report;
    `_error` carries whatever the provider said, which has included the prompt.
    """
    analysis = getattr(record, "ai_analysis", None)
    if isinstance(analysis, dict):
        record.ai_analysis = {k: v for k, v in analysis.items() if k in AI_ANALYSIS_KEEP}
    elif analysis is not None:
        # Not a dict, so nothing inside it can be judged safe.
        record.ai_analysis = None
    # The legacy name is still listed so this keeps working against an ORM
    # object from a deployment that has not run the rename migration yet.
    for attr in ("ai_summary", "vertex_ai_summary"):
        if hasattr(record, attr):
            setattr(record, attr, None)


def fields_for_mode(mode: Optional[str], fields: Optional[Iterable[str]] = None) -> List[str]:
    """Purge means everything. Redact means what the town chose.

    One place to ask, so a caller cannot apply a purge with a redact-sized list
    and report it as a purge.
    """
    if normalise_mode(mode) == PURGE:
        return list(FIELD_IDS_ORDERED)
    return normalise_fields(fields)


def apply_scrub(record: Any, fields: Optional[Iterable[str]] = None) -> List[str]:
    """Clear the chosen fields on one record. Returns what was actually cleared.

    Only the fields asked for. The temptation is to remove "a bit more, to be
    safe", and that is how a town loses the public-records index it is legally
    obliged to keep.
    """
    chosen = set(normalise_fields(fields))
    done: List[str] = []

    if "name" in chosen:
        record.first_name = "[ARCHIVED]"
        record.last_name = "[ARCHIVED]"
        # The keyed fingerprint of the name (Resident history). Left in place,
        # a staff search for the resident's name still found the "archived"
        # request.
        if hasattr(record, "resident_name_index"):
            record.resident_name_index = None
        done.append("name")
    if "email" in chosen:
        record.email = f"archived-{getattr(record, 'id', 0)}@retention.local"
        if hasattr(record, "resident_email_index"):
            record.resident_email_index = None
        done.append("email")
    if "phone" in chosen:
        record.phone = None
        # The setter clears the fingerprint too; explicit for records loaded
        # without the model (and so that this reads as deliberate).
        if hasattr(record, "resident_phone_index"):
            record.resident_phone_index = None
        done.append("phone")
    if (hasattr(record, "pii_index_version")
            and getattr(record, "resident_email_index", None) is None
            and getattr(record, "resident_phone_index", None) is None
            and getattr(record, "resident_name_index", None) is None):
        record.pii_index_version = None
    if "description" in chosen:
        record.description = "[Content archived per retention policy]"
        done.append("description")
    if "custom_fields" in chosen:
        # Emptied rather than set to None: the column is JSON and downstream
        # readers (the work order, the Open311 payload) do `if custom_fields`,
        # which an empty dict answers the same way a null does -- while keeping
        # the column's type honest for anything that reads it as a mapping.
        record.custom_fields = {}
        done.append("custom_fields")
    if "staff_notes" in chosen:
        record.staff_notes = None
        done.append("staff_notes")
    if "media" in chosen:
        record.media_urls = []
        # Photos held back for staff review are the UNredacted originals --
        # faces and plates intact -- and were not cleared at all.
        if hasattr(record, "media_pending_review"):
            record.media_pending_review = []
        # `completion_photo_url` was absent from this catalog entirely, so even
        # a PURGE -- which selects every field in SCRUB_FIELDS -- left the staff
        # completion photo in the column and the file on disk, reachable through
        # the unauthenticated /api/uploads mount. It is a photograph taken at
        # the resident's address; it belongs with the rest of the photos.
        if hasattr(record, "completion_photo_url"):
            record.completion_photo_url = None
        done.append("media")
    if "closing_message" in chosen:
        if hasattr(record, "completion_message"):
            record.completion_message = None
        done.append("closing_message")
    if "ai_analysis" in chosen:
        scrub_ai_analysis(record)
        done.append("ai_analysis")
    if "address" in chosen:
        record.address = None
        done.append("address")
    if "coordinates" in chosen:
        record.lat = None
        record.long = None
        # PostGIS geometry, kept in step with the columns beside it.
        if hasattr(record, "location"):
            record.location = None
        # The parcel a report fell in locates it as precisely as the pin did.
        if hasattr(record, "gis_context"):
            record.gis_context = None
        # Also location, by another name: the asset beside the pin with its
        # distance, and the facilities and similar reports "nearby".
        if hasattr(record, "matched_asset"):
            record.matched_asset = None
        scrub_location_context(record)
        done.append("coordinates")

    # `comments` is deliberately absent: they live in another table and need a
    # session. The caller handles it, and `describe_selection` still lists it so
    # the admin sees one coherent choice.
    return done


def describe_selection(fields: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """The catalog with the current choice marked, for the settings screen.

    A town that has chosen nothing gets every box unticked, which is the
    accurate picture of a policy that has not been written yet.
    """
    chosen = set(normalise_fields(fields))
    return [{**f, "selected": f["id"] in chosen} for f in SCRUB_FIELDS]
