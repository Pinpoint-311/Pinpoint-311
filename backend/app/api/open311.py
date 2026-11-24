import asyncio
from fastapi import APIRouter, Depends, File, HTTPException, status, Query, Request, Response, Body, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_
from sqlalchemy.orm import selectinload
from typing import List, Optional
from datetime import datetime, timedelta, timezone
import re
import uuid
import logging

from app.db.session import get_db
from app.models import ServiceRequest, ServiceDefinition, User, RequestAuditLog, Department, user_departments
from app.schemas import (
    ServiceRequestCreate, ServiceRequestResponse, ServiceRequestDetailResponse,
    ServiceRequestUpdate, ServiceRequestDelete, ManualIntakeCreate, RequestAuditLogResponse,
    PublicArchiveUpdate, Open311CreatedRequestResponse
)
from app.core.auth import get_current_staff
from app.api.scoping import department_scope_filters, scoped_request
from app.services import gis_layers
from slowapi import Limiter
from app.core.client_ip import rate_limit_key

# Keyed on the resolved caller, not slowapi's get_remote_address: behind Caddy
# that is one container address for the whole town, so "5 comments a minute"
# and "10 reports a minute" were town-wide budgets one script could spend on
# everybody's behalf. See app/core/client_ip.py.
limiter = Limiter(key_func=rate_limit_key)
logger = logging.getLogger(__name__)

router = APIRouter()

# The GeoReport v2 routes (discovery, services, service definitions, requests,
# tokens) are declared on this router so their errors take the spec's
# `[{"code", "description"}]` shape. It is folded into `router` at the bottom
# of this module. Everything else here keeps FastAPI's `{"detail": ...}`.
from app.services import open311_format
spec_router = APIRouter(route_class=open311_format.spec_route_class())


# Assignment fields where an explicit null means "nobody", not "unchanged".
# See the loop in update_request_status.
CLEARABLE_ASSIGNMENT_FIELDS = {"assigned_department_id", "assigned_to"}


def generate_request_id() -> str:
    """Generate unique request ID"""
    timestamp = datetime.now().strftime("%Y%m%d")
    unique = uuid.uuid4().hex[:8].upper()
    return f"REQ-{timestamp}-{unique}"


from app.services import road_blocking
from app.services.enqueue import enqueue, enqueue_later
from app.services.public_visibility import publicly_listed_conditions
from app.core.config import get_settings
import redis.asyncio as redis
import json

# Redis cache for public requests (60s TTL)
_settings = get_settings()
redis_client = redis.from_url(_settings.redis_url, decode_responses=True)
CACHE_TTL = 60  # seconds


async def resolve_is_public(db: AsyncSession, requested_is_public) -> bool:
    """Decide a request's public-feed visibility, enforcing the admin setting.

    Residents may only opt out when the town has enabled the `unlisted_reports`
    module. This is enforced server-side on purpose: the checkbox can be absent
    from the UI, but a client could still POST is_public=false, and a town that
    hasn't turned the feature on must not end up with reports quietly missing
    from its public feed.

    Defaults to public whenever the choice is absent or the module is off.
    """
    if requested_is_public is not False:
        return True
    try:
        from app.models import SystemSettings
        result = await db.execute(select(SystemSettings).order_by(SystemSettings.id).limit(1))
        settings_row = result.scalar_one_or_none()
        modules = (settings_row.modules if settings_row else None) or {}
        # `private_reports` was the key's original name; read it too so a town
        # that had already enabled the module doesn't silently lose the setting.
        enabled = modules.get("unlisted_reports", modules.get("private_reports", False))
        return not bool(enabled)
    except Exception as e:
        # FAIL CLOSED. This used to return True "toward the town's configured
        # default", which meant a transient settings-read error published a
        # report the resident had explicitly asked to keep unlisted -- onto the
        # public map, with its description, address and photos, leaving nothing
        # behind but a warning line. Publishing is not undoable: the moment it
        # is listed it can be read, scraped and cached, and honouring the
        # resident's answer costs nothing but a report missing from a listing
        # until an admin looks. Only reached when the resident asked for
        # unlisted, so the town's default is unaffected.
        logger.error(
            "unlisted_reports module check failed; keeping the report unlisted "
            "because the resident asked for it: %s", e
        )
        return False


async def read_settings_row(db: AsyncSession):
    """The SystemSettings singleton, or None if a read fails.

    Only the public listing needs this, and only to learn the archival policy.
    Failing soft is the right direction here for the same reason it is in
    `resolve_is_public`: a settings hiccup should leave the town's reports
    listed, not blank the public map.
    """
    try:
        from app.models import SystemSettings
        result = await db.execute(select(SystemSettings).order_by(SystemSettings.id).limit(1))
        return result.scalar_one_or_none()
    except Exception as e:
        logger.warning(f"settings read failed, public archival policy not applied: {e}")
        return None


def direct_link_filters():
    """The rule for reaching ONE report by its id — a tracking link.

    Deliberately does not filter on `is_public`. Unlisted means "kept out of the
    town's public listing", not "hidden from the person who filed it": the
    resident has the link, staff have the link, and the whole point of the
    setting is that the report is still worked and still trackable.

    Named and shared for the same reason as the listing rule above, and because
    the two are easy to confuse. Adding `is_public` here would look like
    tightening security and would in fact break every tracking link for every
    unlisted report, silently -- the endpoint would 404 and the resident would
    conclude their report had been deleted.

    Two of the four by-id endpoints were also missing the soft-delete clause, so
    a deleted request still served its comments. Folded in here so there is one
    rule rather than four inline copies of most of it.

    NOT for staff by-id endpoints. This helper spread from the public routes it
    was written for into six staff ones (restore, delete, both audit-log reads,
    accept-ai-priority, public-archive), where `deleted_at IS NULL` is exactly
    wrong: `restore_request` could never find the row it exists to restore, so
    it answered 404 every time and the `if not request.deleted_at` check below
    it was unreachable, and a clerk who deleted the wrong report could neither
    put it back nor read the audit entry naming who deleted it. Staff by-id
    lookups go through app/api/scoping.scoped_request, which decides the
    soft-delete clause per endpoint and applies department scoping.
    """
    return (ServiceRequest.deleted_at.is_(None),)


# GeoReport v2 defines `status`, `service_code` and `service_request_id` as
# comma-delimited lists on GET Service Requests -- "can be declared multiple
# times, comma delimited" -- and this API read all of them as one opaque
# string. So `?status=open,closed`, the example a client copies straight out of
# the spec, compared the literal text "open,closed" against a column that only
# ever holds one word and returned an empty array. Not an error: an empty
# array, which an integrator reads as "this town has no open or closed
# reports". Two of the three filters below are fixed here; see the report for
# service_request_id, which this API does not accept at all.
VALID_REQUEST_STATUSES = ("open", "in_progress", "closed")


def parse_csv_filter(raw: Optional[str]) -> Optional[List[str]]:
    """Split a spec-style comma-delimited filter into values, or None.

    Whitespace around a value is trimmed (`open, closed` is what a human types)
    and empty segments are dropped, so a trailing comma is not a filter for the
    empty string. Returns None when there is nothing left to filter on, which
    the callers treat the same as the parameter being absent -- `?status=` and
    `?status=,,` mean "no status filter", not "no results".
    """
    if raw is None:
        return None
    values = [v.strip() for v in raw.split(",")]
    values = [v for v in values if v]
    return values or None


def validated_statuses(raw: Optional[str]) -> Optional[List[str]]:
    """`parse_csv_filter` plus a 400 that names what it did not recognise.

    A misspelt status is worth an error rather than an empty list for the same
    reason the comma bug was worth fixing: silence is indistinguishable from a
    town with no matching reports, and the caller has no way to tell which
    happened. The valid set is closed and small, so the message can just say
    it.
    """
    values = parse_csv_filter(raw)
    if not values:
        return None
    unknown = [v for v in values if v not in VALID_REQUEST_STATUSES]
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unknown status value(s): {', '.join(unknown)}. "
                f"Valid values are: {', '.join(VALID_REQUEST_STATUSES)}."
            ),
        )
    return values


# The staff list: everything open, then closed ones, up to this many.
STAFF_LIST_DEFAULT = 2000
STAFF_LIST_MAX = 5000

# The newest this many when no limit is asked for. Unbounded, one anonymous
# GET built and serialised every report the town ever had.
PUBLIC_LIST_MAX = 1000


@router.get("/public/requests")
@limiter.limit("60/minute")
async def list_public_requests(
    request: Request,
    status: Optional[str] = Query(None, description="Filter by status (comma-delimited, e.g. open,closed)"),
    service_code: Optional[str] = Query(None, description="Filter by service category (comma-delimited)"),
    limit: int = Query(PUBLIC_LIST_MAX, ge=1, le=PUBLIC_LIST_MAX,
                       description=f"Max number of results (newest first; at most {PUBLIC_LIST_MAX})"),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db)
):
    """Public endpoint - List all requests WITHOUT personal information (cached)"""
    # Read before the cache lookup, and put the policy in the key: an admin who
    # changes the number expects the map to change, not to change in up to a
    # minute, and a cached list built under the old policy is exactly the wrong
    # thing to serve back. One indexed singleton row.
    # Parsed before the cache is touched. A 400 for a misspelt status must not
    # depend on whether some earlier caller warmed a key, and the normalised
    # lists are what belongs in the key anyway -- `?status=open,closed` and
    # `?status=closed, open` are the same query and should share one entry.
    statuses = validated_statuses(status)
    service_codes = parse_csv_filter(service_code)

    settings_row = await read_settings_row(db)
    archive_days = getattr(settings_row, "public_archive_days", None) or 0
    # In the key for the same reason as the archive policy: hiding a category
    # must take its reports off the map now, not when the cache expires.
    from app.services.public_visibility import hidden_category_codes
    hidden_codes = await hidden_category_codes(db)

    cache_key = (
        f"public_requests:{','.join(sorted(statuses)) if statuses else 'all'}"
        f":{','.join(sorted(service_codes)) if service_codes else 'all'}:{limit}:{offset}"
        f":arch{archive_days}:hide{','.join(hidden_codes) or '-'}"
    )

    # Try cache first
    try:
        cached = await redis_client.get(cache_key)
        if cached:
            return json.loads(cached)
    except redis.RedisError:
        logger.debug("Redis unavailable for cache read, proceeding without cache")

    # Four ways to be absent from this list, none of which deletes anything:
    # the resident asked for it to be unlisted, staff archived it from public
    # view, the town's policy aged it out, or its category is hidden. All of them remain reachable by
    # direct tracking link (the by-id endpoints below) and fully visible to
    # staff. See app/services/public_visibility.py.
    query = select(ServiceRequest).where(*publicly_listed_conditions(settings_row, hidden_codes))

    if statuses:
        query = query.where(ServiceRequest.status.in_(statuses))
    if service_codes:
        query = query.where(ServiceRequest.service_code.in_(service_codes))

    query = query.order_by(ServiceRequest.requested_datetime.desc())
    if limit:
        query = query.limit(limit)
    if offset:
        query = query.offset(offset)
    result = await db.execute(query)
    requests = result.scalars().all()
    
    # Build response - EXCLUDE large base64 media data for performance
    # Use has_media flags instead so frontend knows if media exists
    response_data = [
        {
            "service_request_id": r.service_request_id,
            "service_code": r.service_code,
            "service_name": r.service_name,
            "description": r.description[:500] if r.description else None,  # Truncate long descriptions
            "status": r.status,
            "address": r.address,
            "lat": r.lat,
            "long": r.long,
            "requested_datetime": r.requested_datetime.isoformat() if r.requested_datetime else None,
            "updated_datetime": r.updated_datetime.isoformat() if r.updated_datetime else None,
            "closed_substatus": r.closed_substatus,
            "media_urls": [],  # Excluded from list - use photo_count
            "photo_count": len(r.media_urls or []),  # Number of photos attached
            "completion_message": r.completion_message[:200] if r.completion_message else None,
            "completion_photo_url": None,  # Excluded from list - use has_completion_photo flag
            "has_completion_photo": bool(r.completion_photo_url),  # Flag indicating completion photo exists
        }
        for r in requests
    ]
    
    # Cache the response
    try:
        await redis_client.setex(cache_key, CACHE_TTL, json.dumps(response_data))
    except redis.RedisError:
        logger.debug("Redis unavailable for cache write, continuing without caching")
    
    return response_data


@router.get("/public/requests/{request_id}")
@limiter.limit("120/minute")
async def get_public_request_detail(request: Request, request_id: str, db: AsyncSession = Depends(get_db)):
    """Get full public request details including media - for detail view"""
    result = await db.execute(
        select(ServiceRequest).options(
            selectinload(ServiceRequest.assigned_department)
        ).where(
            ServiceRequest.service_request_id == request_id,
            *direct_link_filters(),
        )
    )
    sr = result.scalar_one_or_none()
    if not sr:
        raise HTTPException(status_code=404, detail="Request not found")
    
    # Return full details including media and assignment (but still excluding PII)
    return {
        "service_request_id": sr.service_request_id,
        "service_code": sr.service_code,
        "service_name": sr.service_name,
        "description": sr.description,  # Full description
        "status": sr.status,
        "address": sr.address,
        "lat": sr.lat,
        "long": sr.long,
        "requested_datetime": sr.requested_datetime.isoformat() if sr.requested_datetime else None,
        "updated_datetime": sr.updated_datetime.isoformat() if sr.updated_datetime else None,
        "closed_substatus": sr.closed_substatus,
        "media_urls": sr.media_urls or [],  # Full array of photo data for detail view
        # The COUNT of photos held back for a staff check -- never the photos,
        # which are unredacted by definition and live on the staff-only detail
        # schema. Without this the resident who attached one sees a report with
        # no photo and no explanation, which reads as "it was lost"; the tracker
        # says "waiting to be checked" instead. See
        # models.ServiceRequest.photos_pending_review.
        "photos_pending_review": sr.photos_pending_review,
        "completion_message": sr.completion_message,
        "completion_photo_url": sr.completion_photo_url,  # Full completion photo
        "assigned_department_name": sr.assigned_department.name if sr.assigned_department else None,
    }


from app.models import RequestComment
# Only the narrowed model here. `RequestCommentResponse` still exists and is
# still correct -- app/api/comments.py serves it behind get_current_staff and
# the dashboard reads user_id and visibility off it -- but it is no longer in
# scope in this module, so a public route added to this file cannot reach for
# it by autocomplete.
from app.schemas import PublicRequestCommentResponse


@router.get("/public/requests/{request_id}/comments",
            response_model=List[PublicRequestCommentResponse])
async def get_public_comments(request_id: str, db: AsyncSession = Depends(get_db)):
    """Get external/public comments for a request - no auth required.

    Staff identity is redacted, the same way the public audit log below
    redacts its actor to "Staff". This returned the employee's real username
    and internal user id to anyone who opened the report.
    """
    # Find the request
    result = await db.execute(
        select(ServiceRequest).where(
            ServiceRequest.service_request_id == request_id, *direct_link_filters())
    )
    request = result.scalar_one_or_none()
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    # Get only external comments
    comments_result = await db.execute(
        select(RequestComment)
        .where(RequestComment.service_request_id == request.id)
        .where(RequestComment.visibility == 'external')
        .order_by(RequestComment.created_at.asc())
    )
    return [
        PublicRequestCommentResponse.redacted(c)
        for c in comments_result.scalars().all()
    ]


@router.post("/public/requests/{request_id}/comments", response_model=PublicRequestCommentResponse)
@limiter.limit("5/minute")
async def add_public_comment(
    request: Request,
    request_id: str,
    content: str = Body(..., min_length=1, max_length=1000, embed=True),
    db: AsyncSession = Depends(get_db)
):
    """Add a public comment to a request - no auth required, always external visibility"""
    # Find the request
    result = await db.execute(
        select(ServiceRequest).where(
            ServiceRequest.service_request_id == request_id, *direct_link_filters())
    )
    sr = result.scalar_one_or_none()
    if not sr:
        raise HTTPException(status_code=404, detail="Request not found")
    
    # Moderate the public comment. Explicit/abusive content is rejected (400);
    # mild profanity posts but flags the request for staff. Never silently drops.
    from app.services.content_moderation import screen_text
    mod = await screen_text(content)
    if mod.should_block:
        raise HTTPException(
            status_code=400,
            detail="Your comment contains explicit or abusive language and can't be posted. "
                   "Rephrase it without offensive language.",
        )
    if mod.flagged:
        # Moderation only. This endpoint is unauthenticated by design, and
        # `flagged` used to double as the legal-hold marker retention read --
        # so mild profanity in a comment on somebody else's report exempted
        # that reporter's PII from the town's retention policy permanently.
        # `sr.legal_hold` is deliberately untouched here; only the admin path
        # in update_request_status writes it.
        sr.flagged = True
        sr.flag_reason = (mod.reason() + " (public comment)")[:255]

    # Create external comment (anonymous - "Resident")
    comment = RequestComment(
        service_request_id=sr.id,
        username="Resident",
        content=content,
        visibility="external"
    )
    db.add(comment)

    # Put it on the timeline. `comment_added` is a documented action on
    # RequestAuditLog and is rendered in both the resident tracker and the
    # staff dashboard, and until now nothing anywhere wrote one -- so a
    # timeline that showed a report being filed, routed and closed silently
    # omitted every word the resident said about it in between.
    #
    # The text itself is deliberately not copied here. It already lives in
    # request_comments, which is what the retention policy scrubs; duplicating
    # it into the audit trail would put a copy somewhere the scrub does not
    # reach, and the audit chain is append-only by design.
    db.add(RequestAuditLog(
        service_request_id=sr.id,
        action="comment_added",
        new_value="external",
        actor_type="resident",
        actor_name="Resident",
    ))
    await db.commit()
    await db.refresh(comment)

    # Mirror the comment to linked govtech platforms. Enqueued rather than
    # called: the comment is already saved, and a broker that is down must not
    # turn a saved comment into an error the resident reads as "try again".
    from app.tasks.integrations import push_comment_to_integrations
    enqueue(push_comment_to_integrations, comment.id)

    # Tell whoever is working the request that a resident has said something.
    # Without this a reply sits unread until somebody happens to open the
    # request, which from the resident's side is indistinguishable from being
    # ignored. `actor` matches no staff username, so nobody is skipped.
    from app.tasks.service_requests import notify_staff_of_activity
    enqueue(notify_staff_of_activity, sr.id, "comments", actor="Resident")

    return PublicRequestCommentResponse.redacted(comment)


# ============ Audit Log Endpoints ============

@router.get("/requests/{request_id}/audit-log", response_model=List[RequestAuditLogResponse])
async def get_audit_log(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Get audit log for a request (staff only - full history)

    `include_deleted`: the entry recording who deleted a report, and why, is
    the entry most likely to be asked for. Refusing to serve it once the delete
    lands is the opposite of an audit trail.
    """
    request = await scoped_request(
        db, current_user, service_request_id=request_id, include_deleted=True
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    audit_result = await db.execute(
        select(RequestAuditLog)
        .where(RequestAuditLog.service_request_id == request.id)
        .order_by(RequestAuditLog.created_at.asc())
    )
    return audit_result.scalars().all()


@router.get("/requests/{request_id}/audit-log/verify")
async def verify_audit_log(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Verify the tamper-evidence of a request's audit trail.

    Recomputes each entry's chained HMAC-SHA256 from its stored fields +
    stored previous_hash and reports any mismatch — proving to a records
    officer that the log has not been altered since it was written.
    Entries written before the keyed-chain upgrade are accepted under the
    legacy unkeyed hash and counted separately, so an operator can see how
    much of the trail carries the stronger guarantee.
    """
    from app.models import compute_request_audit_hash, compute_request_audit_hash_legacy
    request = await scoped_request(
        db, current_user, service_request_id=request_id, include_deleted=True
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    # The chain is table-wide, not per request: each row links to the row
    # written just before it, whichever request that was. So each entry's link
    # is checked against its predecessor by id, fetched alongside it.
    from sqlalchemy.orm import aliased
    prev = aliased(RequestAuditLog)
    predecessor_hash = (
        select(prev.entry_hash)
        .where(prev.id < RequestAuditLog.id)
        .order_by(prev.id.desc())
        .limit(1)
        .correlate(RequestAuditLog)
        .scalar_subquery()
    )
    rows = (await db.execute(
        select(RequestAuditLog, predecessor_hash)
        .where(RequestAuditLog.service_request_id == request.id)
        .order_by(RequestAuditLog.id.asc())
    )).all()
    entries = [row[0] for row in rows]

    tampered = []
    legacy_scheme = []
    unlinked = {}          # entry id -> the previous_hash that did not match
    seen_hashed = False
    for e, before in rows:
        if not e.entry_hash:
            # Unhashed rows predate hashing. Once this request has a hashed
            # row, an unhashed one after it was written around the chain.
            if seen_hashed:
                tampered.append(e.id)
            continue
        seen_hashed = True
        if compute_request_audit_hash(e, e.previous_hash) == e.entry_hash:
            pass  # keyed (HMAC) chain — strongest guarantee
        elif compute_request_audit_hash_legacy(e, e.previous_hash) == e.entry_hash:
            legacy_scheme.append(e.id)  # pre-HMAC row, still chain-consistent
        else:
            tampered.append(e.id)
            continue
        if e.previous_hash != before:
            unlinked[e.id] = e.previous_hash

    # A link that names no row at all means the row it named was removed. One
    # that names a row other than the one just before it is two writers that
    # linked to the same predecessor before the chain lock existed (or wrote a
    # flush out of order): the HMAC rules out a forged link, so it is reported
    # but not counted as tampering.
    concurrent = []
    if unlinked:
        named = {h for h in unlinked.values() if h}
        present = set((await db.execute(
            select(RequestAuditLog.entry_hash).where(RequestAuditLog.entry_hash.in_(named))
        )).scalars().all()) if named else set()
        for entry_id, link in unlinked.items():
            if link and link in present:
                concurrent.append(entry_id)
            else:
                tampered.append(entry_id)
        tampered.sort()

    hashed = [e for e in entries if e.entry_hash]
    return {
        "service_request_id": request_id,
        "total_entries": len(entries),
        "verified_entries": len(hashed),
        "legacy_unhashed": len(entries) - len(hashed),
        "legacy_scheme_entries": len(legacy_scheme),
        "legacy_scheme_entry_ids": legacy_scheme,
        "concurrent_link_entry_ids": concurrent,
        "intact": len(tampered) == 0,
        "tampered_entry_ids": tampered,
    }


@router.get("/public/requests/{request_id}/audit-log")
async def get_public_audit_log(request_id: str, db: AsyncSession = Depends(get_db)):
    """Get public audit log for a request - shows status changes only, no internal details.
    Staff usernames are redacted from public responses."""
    result = await db.execute(
        select(ServiceRequest).where(
            ServiceRequest.service_request_id == request_id,
            *direct_link_filters(),
        )
    )
    request = result.scalar_one_or_none()
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    # Only return submitted and status_change events (not assignments which may be internal)
    #
    # `comment_added` joins them, but only for comments the resident can
    # already read. An internal staff note is written to the same timeline with
    # new_value="internal", and surfacing even its existence here would tell
    # the public that staff had discussed a report privately -- which is the
    # thing the internal/external split exists to keep separate. The comment
    # text is never in the audit row either way; this is a marker, and the
    # words come from the comments endpoint.
    audit_result = await db.execute(
        select(RequestAuditLog)
        .where(RequestAuditLog.service_request_id == request.id)
        .where(or_(
            RequestAuditLog.action.in_(["submitted", "status_change"]),
            (RequestAuditLog.action == "comment_added")
            & (RequestAuditLog.new_value == "external"),
        ))
        .order_by(RequestAuditLog.created_at.asc())
    )
    entries = audit_result.scalars().all()
    
    # Redact staff usernames from public audit log
    return [
        {
            "id": e.id,
            "action": e.action,
            "old_value": e.old_value,
            "new_value": e.new_value,
            "actor_type": e.actor_type,
            "actor_name": e.actor_name if e.actor_type == "resident" else "Staff",
            "created_at": e.created_at,
            "extra_data": _public_audit_extra(e, request.completion_message),
        }
        for e in entries
    ]


# The only audit extra_data a resident may see: how a closed report was closed.
# extra_data is a free-form staff-side column -- a manual intake's "submitted"
# row carries the assignee's username, the routing department, the priority
# override and whether staff notes exist -- so passing it through verbatim
# undid the actor_name redaction above. Allow-list, not deny-list, so the next
# key someone adds stays internal by default.
_PUBLIC_AUDIT_EXTRA_KEYS = ("substatus", "completion_message")


def _public_audit_extra(entry, completion_message: Optional[str] = None) -> Optional[dict]:
    """`completion_message` is the request's current one, not the copy in the
    audit row: retention scrubs the request's field, and the append-only audit
    row cannot be scrubbed, so serving the row's copy would outlive the scrub."""
    if entry.action != "status_change" or not isinstance(entry.extra_data, dict):
        return None
    kept = {k: entry.extra_data[k] for k in _PUBLIC_AUDIT_EXTRA_KEYS if k in entry.extra_data}
    if "completion_message" in kept:
        if completion_message:
            kept["completion_message"] = completion_message
        else:
            del kept["completion_message"]
    return kept or None



async def check_jurisdiction(
    jurisdiction_id: Optional[str] = Query(None, max_length=100,
                                           description="Accepted; must match the configured id when one is set"),
    db: AsyncSession = Depends(get_db),
):
    """GeoReport v2 `jurisdiction_id`, validated against the town's optional setting.

    A route dependency (declared in the decorator) so the handlers' own
    signatures stay what direct callers and tests use.
    """
    if jurisdiction_id is None or not jurisdiction_id.strip():
        return
    from app.services import open311_keys
    config = await open311_keys.read_settings(db)
    if not open311_keys.jurisdiction_matches(config.jurisdiction_id, jurisdiction_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="jurisdiction_id is not served by this endpoint")


DISCOVERY_CHANGESET = "2026-10-18T00:00:00Z"


@spec_router.get("/discovery.json")
async def open311_discovery(request: Request):
    """
    Open311 v2 Discovery endpoint — API metadata and capability advertisement.

    Per the Open311 GeoReport v2 specification, this endpoint allows consumers
    to discover what this API supports, what endpoints are available, and
    the changeset/versioning information.
    """
    base_url = str(request.base_url).rstrip("/")

    return {
        "changeset": DISCOVERY_CHANGESET,
        "contact": "You may email support@pinpoint311.org for any questions or issues.",
        # GeoReport v2 defines key_service as human-readable instructions for
        # getting an API key. This once pointed at the STAFF sign-in, which
        # issues no Open311 key; keys are issued by the town's administrators.
        "key_service": (
            "POST requests.json requires an api_key. Keys are issued by this town's "
            "administrators (Admin Console > Integrations > Open311 API keys); contact "
            "the town to request one. GET requests are public and need no key."
        ),
        "type": "production",
        "endpoints": [
            {
                "specification": "http://wiki.open311.org/GeoReport_v2",
                "url": f"{base_url}/api/open311/v2",
                "changeset": DISCOVERY_CHANGESET,
                "type": "production",
                "formats": ["application/json", "text/xml"]
            }
        ],
        "extensions": {
            "public_portal": {
                "description": "Public request tracking with PII redaction",
                "endpoints": [
                    "GET /public/requests",
                    "GET /public/requests/{id}",
                    "GET /public/requests/{id}/comments",
                    "POST /public/requests/{id}/comments",
                    "GET /public/requests/{id}/audit-log"
                ]
            },
            "ai_triage": {
                "description": "Automated priority scoring on submission",
                "endpoints": [
                    "POST /requests/{id}/accept-ai-priority"
                ]
            },
            "asset_linking": {
                "description": "Link requests to infrastructure assets",
                "endpoints": [
                    "GET /requests/asset/{id}/related"
                ]
            }
        }
    }


@spec_router.get("/discovery.xml")
async def open311_discovery_xml(request: Request):
    """Open311 v2 Discovery endpoint, XML."""
    payload = await open311_discovery(request)
    return open311_format.render(request.url.path, "discovery", payload)


# Our custom question types -> GeoReport v2 attribute datatypes.
_QUESTION_DATATYPES = {
    "text": "string",
    "textarea": "text",
    "number": "number",
    "date": "datetime",
    "select": "singlevaluelist",
    "radio": "singlevaluelist",
    "yes_no": "singlevaluelist",
    "checkbox": "multivaluelist",
}


def _custom_questions(service) -> list:
    """The category's custom questions, as the admin editor stores them."""
    config = getattr(service, "routing_config", None) or {}
    questions = config.get("custom_questions") if isinstance(config, dict) else None
    return [q for q in (questions or []) if isinstance(q, dict) and q.get("id") and q.get("label")]


def _question_options(question: dict) -> list:
    if question.get("type") == "yes_no":
        return ["Yes", "No"]
    return [str(o) for o in (question.get("options") or [])]


def _question_attributes(service) -> list:
    """GeoReport v2 `attributes` for a category: its custom questions.

    The code is the question's stable id; the answer is posted back as
    `attribute[<code>]` and stored under the question's label, which is how the
    resident portal stores it, so staff see one format whichever way a report
    arrived.
    """
    attributes = []
    for order, q in enumerate(_custom_questions(service), start=1):
        datatype = _QUESTION_DATATYPES.get(q.get("type"), "string")
        if datatype == "multivaluelist" and not _question_options(q):
            datatype = "string"
        attr = {
            "variable": True,
            "code": str(q["id"]),
            "datatype": datatype,
            "required": bool(q.get("required")),
            "datatype_description": str(q.get("placeholder") or ""),
            "order": order,
            "description": str(q["label"]),
        }
        if datatype in ("singlevaluelist", "multivaluelist"):
            attr["values"] = [{"key": o, "name": o} for o in _question_options(q)]
        attributes.append(attr)
    return attributes


@spec_router.get("/services/{service_code}.json", dependencies=[Depends(check_jurisdiction)])
async def get_service_definition(service_code: str, db: AsyncSession = Depends(get_db)):
    """
    Open311 v2 Service Definition endpoint.

    `attributes` are the category's custom questions, posted back as
    `attribute[code]`. The standard request fields (description, address_string,
    lat/long, email, names, phone, media_url) are not attributes in GeoReport
    v2 and are not listed; `location_mode` says whether this category asks for
    a location (`required`, `optional`, or `hidden` -- a location sent anyway is
    dropped).
    """
    result = await db.execute(
        select(ServiceDefinition)
        .where(
            ServiceDefinition.service_code == service_code,
            ServiceDefinition.is_active == True
        )
        .options(selectinload(ServiceDefinition.departments))
    )
    service = result.scalar_one_or_none()

    if not service:
        raise HTTPException(status_code=404, detail=f"Service not found: {service_code}")

    from app.services import location_policy
    location_mode = location_policy.normalise_mode(getattr(service, "location_mode", None))

    return {
        "service_code": service.service_code,
        "attributes": _question_attributes(service),
        # Extensions, outside the spec's two fields.
        "service_name": service.service_name,
        "description": service.description,
        "metadata": _has_metadata(service),
        "type": "realtime",
        "keywords": service.service_name.lower(),
        "group": "municipal",
        "routing_mode": getattr(service, "routing_mode", None) or "township",
        "location_mode": location_mode,
        "translations_available": list((getattr(service, "translations", None) or {}).keys()),
        "departments": [d.name for d in (getattr(service, "departments", None) or [])],
    }


@spec_router.get("/services/{service_code}.xml", dependencies=[Depends(check_jurisdiction)])
async def get_service_definition_xml(request: Request, service_code: str,
                                     db: AsyncSession = Depends(get_db)):
    """Open311 v2 Service Definition endpoint, XML."""
    payload = await get_service_definition(service_code=service_code, db=db)
    return open311_format.render(request.url.path, "service_definition", payload)


def _has_metadata(service) -> bool:
    """GeoReport v2 `metadata`: does the definition endpoint have attributes?

    One function for both endpoints, so the list and the definition cannot
    disagree about the same service (they once did).
    """
    return bool(_question_attributes(service))


@spec_router.get("/tokens/{service_request_id}.json", dependencies=[Depends(check_jurisdiction)])
async def lookup_request_by_token(service_request_id: str, db: AsyncSession = Depends(get_db)):
    """
    Open311 v2 Token Lookup endpoint: `[{"service_request_id", "token"}]`.

    Reports are created synchronously here, so POST requests.json already
    answers with the service_request_id and the token IS that id. This lookup
    exists for clients written to the spec's token flow. It follows the
    tracking-link rule (an unlisted report still resolves for the person
    holding its id) and returns nothing else about the report.
    """
    result = await db.execute(
        select(ServiceRequest.service_request_id).where(
            ServiceRequest.service_request_id == service_request_id,
            *direct_link_filters(),
        )
    )
    found = result.scalar_one_or_none()

    if not found:
        raise HTTPException(status_code=404, detail="Service request not found")

    return [{"service_request_id": found, "token": service_request_id}]


@spec_router.get("/tokens/{service_request_id}.xml", dependencies=[Depends(check_jurisdiction)])
async def lookup_request_by_token_xml(request: Request, service_request_id: str,
                                      db: AsyncSession = Depends(get_db)):
    """Open311 v2 Token Lookup endpoint, XML."""
    payload = await lookup_request_by_token(service_request_id=service_request_id, db=db)
    return open311_format.render(request.url.path, "service_requests", payload)


@spec_router.get("/services.json", dependencies=[Depends(check_jurisdiction)])
async def list_open311_services(db: AsyncSession = Depends(get_db)):
    """Open311 v2 compatible - List services"""
    result = await db.execute(
        select(ServiceDefinition).where(ServiceDefinition.is_active == True)
    )
    services = result.scalars().all()
    return [
        {
            "service_code": s.service_code,
            "service_name": s.service_name,
            "description": s.description,
            # GeoReport v2's flag for "GET /services/{code}.json has attributes
            # worth fetching". Computed by the same function the definition
            # endpoint uses; the test pins the two together.
            "metadata": _has_metadata(s),
            "type": "realtime",
            "keywords": s.service_name.lower(),
            "group": "municipal"
        }
        for s in services
    ]


@spec_router.get("/services.xml", dependencies=[Depends(check_jurisdiction)])
async def list_open311_services_xml(request: Request, db: AsyncSession = Depends(get_db)):
    """Open311 v2 compatible - List services, XML."""
    payload = await list_open311_services(db=db)
    return open311_format.render(request.url.path, "services", payload)


# A phone photo is a few megabytes; three of them plus form overhead is the
# realistic ceiling for one submission.
#
# This is the LAST of three ceilings, not the first, and it cannot be the first:
# by the time this handler runs, FastAPI has already parsed the multipart body
# and spooled anything over 1MB to the container's disk. Caddy's `request_body
# max_size` refuses an oversized body at the edge and BodySizeLimitMiddleware
# refuses it before routing; this one is what makes "under 12 MB" the message a
# resident actually sees.
MAX_SCREEN_BYTES = 12 * 1024 * 1024


def _screen_rate_key(request: Request) -> str:
    """Rate-limit key for photo screening: the caller, not the proxy.

    slowapi's default `get_remote_address` reads request.client.host, which
    behind Caddy is one container address for every resident in town -- one
    global bucket, i.e. a denial-of-service switch rather than a per-abuser cap.

    This used to fix that by trusting the LEFTMOST X-Forwarded-For entry
    whenever the peer was private. Behind Caddy the peer always is, and Caddy
    appends to whatever header the client sent, so the leftmost entry is the
    client's own text: one caller could mint a fresh 12/minute bucket per
    request and spend the whole global ceiling alone. app/core/client_ip
    resolves the address the same way every other limiter does, from the
    trusted end of the chain.
    """
    return rate_limit_key(request)


@router.post("/photos/screen")
# Unauthenticated, like the rest of resident intake -- a resident has no account
# to sign in to. But unlike the rest of it this endpoint spends money on every
# call (a Vision annotate) and holds an image in the database, so it is limited
# harder than create_request's 10/minute.
#
# Two dimensions, deliberately. Twelve a minute per CALLER is four full
# three-photo forms, which no real resident approaches. The second, global limit
# is the spend ceiling: it bounds what the whole deployment can be made to spend
# at Google in a minute no matter how many addresses are asking, and it is set
# far enough above the per-caller limit that a town's genuine peak never reaches
# it. Without the per-caller dimension the global one is a switch any single
# client can flip to deny screening to everybody -- see _screen_rate_key.
@limiter.limit("240/minute", key_func=lambda request: "photos:screen:global")
@limiter.limit("12/minute", key_func=_screen_rate_key)
async def screen_photo(
    request: Request,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Moderate and blur one photo now, and hand back a handle for it.

    This is the same screening the create-request POST does, moved off the
    Submit button and onto the moment the resident picks the photo -- see
    photo_handles for why. The resident is still typing their description while
    this runs, so the round trip costs them nothing, and by the time they press
    Submit the answer is already in the database.

    Additive, not a replacement: an Open311 client or a connector that POSTs
    media_urls directly still gets the inline screen at submit time, unchanged.

    The bytes that come back out are the REDACTED ones. The original is decoded,
    screened, blurred and dropped inside this call and is never written
    anywhere, which is the same guarantee the inline path makes -- see
    image_redaction's module docstring.
    """
    import base64

    raw = await file.read(MAX_SCREEN_BYTES + 1)
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty upload")
    if len(raw) > MAX_SCREEN_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="That photo is too large. Choose one under 12 MB.",
        )

    mime = (file.content_type or "").lower()
    if not mime.startswith("image/"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="That file is not an image.")

    from app.services import image_redaction, photo_handles, photo_provenance

    # Read now: the bytes that are kept have had their metadata stripped.
    provenance = await asyncio.to_thread(photo_provenance.read_marker, raw)
    media = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
    verdict, batch = await image_redaction.screen_and_redact([media])

    if verdict.should_block:
        # Told now, while the resident is still looking at the photo they just
        # chose, instead of after they have filled in the whole form. No bytes
        # are stored: the handle exists only so the submit path can recognise
        # and refuse it if the client sends it anyway.
        handle = await photo_handles.mint(db, verdict="blocked", reason="explicit")
        await db.commit()
        return {
            "handle": handle,
            "status": "blocked",
            "message": "This photo appears to contain explicit or graphic content and "
                       "can't be used. Choose a different one.",
        }

    if batch.withheld or not batch.media:
        # The detector could not be reached or could not blur. The report must
        # still be submittable, so the client resends these bytes with the
        # report and they land in media_pending_review for staff -- we do not
        # keep an unscreened original here.
        reason = (batch.withheld[0]["reason"] if batch.withheld else "no-result")
        handle = await photo_handles.mint(db, verdict="needs_review", reason=reason)
        await db.commit()
        return {
            "handle": handle,
            "status": "needs_review",
            "reason": reason,
            # Not "a staff member will review this photo". Nothing here queues
            # a person: this photo goes inline with the report and is screened
            # AGAIN at submit, and a human is only involved if that second pass
            # also fails to clear it. Promising a review that the submit path
            # routinely makes unnecessary is how a photo came to be published
            # under a message saying it would not be.
            "message": "We couldn't check this photo automatically. It's attached, and "
                       "it won't appear publicly until it has been checked.",
        }

    if batch.media[0] == media:
        # Our own pipeline never hands back the bytes it was given: a blur
        # re-encodes, and a clean photo still goes through strip_exif. Identical
        # bytes therefore mean nothing in this module processed this image, and
        # certifying it "ready" would publish it unmoderated, unblurred and with
        # its EXIF GPS block intact. Refuse to be the thing that says it is
        # fine.
        logger.warning("[SCREEN PHOTO] unprocessed bytes came back; holding for review")
        handle = await photo_handles.mint(db, verdict="needs_review", reason="unprocessed")
        await db.commit()
        return {
            "handle": handle,
            "status": "needs_review",
            "reason": "unprocessed",
            # Not "a staff member will review this photo". Nothing here queues
            # a person: this photo goes inline with the report and is screened
            # AGAIN at submit, and a human is only involved if that second pass
            # also fails to clear it. Promising a review that the submit path
            # routinely makes unnecessary is how a photo came to be published
            # under a message saying it would not be.
            "message": "We couldn't check this photo automatically. It's attached, and "
                       "it won't appear publicly until it has been checked.",
        }

    handle = await photo_handles.mint(
        db, verdict="ready", media=batch.media[0], faces=batch.faces, plates=batch.plates,
        provenance=provenance,
    )
    await db.commit()
    return {
        "handle": handle,
        "status": "ready",
        "faces": batch.faces,
        "plates": batch.plates,
        # The redacted image, so the thumbnail the resident sees is the one the
        # town will actually publish -- blurred faces and all. Showing them the
        # unblurred original they picked would misrepresent what gets stored.
        "preview": batch.media[0],
    }


# ---------------------------------------------------------------------------
# First-party intake: the town's own resident portal
# ---------------------------------------------------------------------------
#
# Why the portal does not post to POST /requests.json any more
# ------------------------------------------------------------
# GeoReport v2 requires an `api_key` on POST requests.json, and this deployment
# now enforces it (unless an admin turns on anonymous Open311 submissions). The
# resident portal cannot hold a key: anything shipped to a browser is public,
# so a "portal key" in the bundle would be a key every scraper has, and
# revoking it would take the town's own form down.
#
# So the two callers are split by route rather than by secret:
#
#   POST /requests.json   the GeoReport v2 interface for third-party clients.
#                         Form-encoded or JSON, spec fields, array response,
#                         spec errors, api_key required, per-key limits.
#   POST /portal/requests the portal's own route. The body and response it
#                         always had, no key, 10/minute per client address.
#
# The portal route only accepts browser submissions from the town's own origin,
# decided server-side from headers page script cannot set: `Sec-Fetch-Site:
# same-origin`, or (for browsers that predate Fetch Metadata) an `Origin` equal
# to this host or a configured CORS origin. That stops a third-party WEBSITE
# from having its visitors' browsers file reports through the portal route,
# and stops an integrator from wandering onto it by accident.
#
# What it is not: a barrier against a script that forges those headers. Such a
# script gets exactly what any resident with a browser gets -- one report at a
# time, 10 a minute from its address, every report moderated and every photo
# redacted -- which is the deliberate, pre-existing public intake. The api_key
# is what identifies, budgets and revokes an INTEGRATOR; it never was, and
# cannot be, what keeps the public from filing reports on a public form.

def _first_party_origin_ok(request: Request) -> bool:
    """True when the browser says this POST came from the town's own pages."""
    import os
    from urllib.parse import urlsplit

    site = (request.headers.get("sec-fetch-site") or "").lower()
    if site == "same-origin":
        return True
    origin = (request.headers.get("origin") or "").strip()
    if not origin or origin == "null":
        return False
    configured = [o.strip().rstrip("/") for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
    if not configured:
        # The same development defaults app.main gives CORS when unset.
        configured = ["http://localhost:5173", "http://localhost:3000",
                      "http://127.0.0.1:5173", "http://127.0.0.1:3000"]
    if origin.rstrip("/") in configured:
        return True
    if site in ("cross-site", "same-site"):
        # A modern browser told us it is NOT our origin; believe it over Host.
        return False
    host = (request.headers.get("host") or "").strip().lower()
    return bool(host) and urlsplit(origin).netloc.lower() == host


@router.post("/portal/requests", response_model=Open311CreatedRequestResponse,
             status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_request(
    request: Request,
    request_data: ServiceRequestCreate,
    db: AsyncSession = Depends(get_db)
):
    """File a report from the town's resident portal (first-party, browser only).

    Third-party clients use the GeoReport v2 `POST /requests.json` with an
    api_key instead. See the note above for why the two are separate routes.
    """
    if not _first_party_origin_ok(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This route is for the town's own report form. Open311 clients: "
                   "POST /api/open311/v2/requests.json with an api_key.",
        )
    # The portal uploads photos; it never links them. A URL here could only be
    # published unscreened or fetched by the server on a stranger's behalf.
    from app.services import photo_handles
    if any(not (isinstance(m, str) and (photo_handles.is_handle(m) or m.startswith("data:image/")))
           for m in (request_data.media_urls or [])):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Photos must be uploaded, not linked.")
    request_data.matched_asset = await _verified_asset(db, request_data.matched_asset)
    request_data.custom_fields = await _portal_custom_fields(db, request_data)
    return await _intake_resident_report(db, request_data, source="resident_portal")


def _feature_asset_id(feature) -> str:
    """The id the portal sends for a picked asset: asset_id, else id."""
    props = feature.get("properties") if isinstance(feature, dict) else None
    props = props if isinstance(props, dict) else {}
    value = props.get("asset_id") or props.get("id") or feature.get("id")
    return str(value).strip() if value not in (None, "") else ""


async def _verified_asset(db: AsyncSession, claimed) -> Optional[dict]:
    """The picked asset as the town's own layer describes it, or None.

    The browser's copy is not trusted: staff, work orders and the research
    export read these properties as the town's data. Looked up by layer id (or
    name, which is what the portal sends) and asset id among the layers shown
    to residents; anything not found there is dropped.
    """
    if not isinstance(claimed, dict):
        return None
    asset_id = str(claimed.get("asset_id") or "").strip()
    if not asset_id or len(asset_id) > 200:
        return None
    from app.models import MapLayer
    query = select(MapLayer).where(MapLayer.is_active == True,
                                   MapLayer.show_on_resident_portal == True)
    layer_id = claimed.get("layer_id")
    if isinstance(layer_id, int) and not isinstance(layer_id, bool) and layer_id > 0:
        query = query.where(MapLayer.id == layer_id)
    elif isinstance(claimed.get("layer_name"), str) and claimed["layer_name"].strip():
        query = query.where(MapLayer.name == claimed["layer_name"].strip()[:100])
    else:
        return None
    for layer in (await db.execute(query)).scalars().all():
        geojson = layer.geojson if isinstance(layer.geojson, dict) else {}
        for feature in geojson.get("features") or []:
            if isinstance(feature, dict) and _feature_asset_id(feature) == asset_id:
                props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
                return {
                    "layer_name": layer.name,
                    "layer_id": layer.id,
                    "asset_id": asset_id,
                    "asset_type": props.get("asset_type") or layer.name,
                    "properties": props,
                    "distance_meters": 0,
                }
    return None


async def _portal_custom_fields(db: AsyncSession, request_data: ServiceRequestCreate) -> dict:
    """The portal's answers, checked against the category's questions.

    Same rules as the Open311 path (_map_attributes) for what is kept: keyed by
    question label, a list question's answer must be one of its options.
    Answers to questions the category does not ask are dropped (a draft can
    carry them over from another category). Required answers are left to the
    form, as before.
    """
    answers = request_data.custom_fields or {}
    if not answers:
        return {}
    service = (await db.execute(
        select(ServiceDefinition).where(ServiceDefinition.service_code == request_data.service_code,
                                        ServiceDefinition.is_active == True)
    )).scalar_one_or_none()
    if service is None:
        return {}  # intake refuses the unknown category
    kept: dict = {}
    for question in _custom_questions(service):
        label = question["label"]
        if label not in answers:
            continue
        raw = answers[label]
        values = raw if isinstance(raw, list) else [raw]
        values = [str(v).strip() for v in values if v is not None and str(v).strip()]
        if not values:
            continue
        options = _question_options(question)
        datatype = _QUESTION_DATATYPES.get(question.get("type"), "string")
        if datatype in ("singlevaluelist", "multivaluelist") and options:
            if any(v not in options for v in values):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"Choose one of the listed answers for {label}.")
        if datatype == "multivaluelist":
            kept[label] = values
        else:
            if len(values) > 1:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"{label} takes one answer.")
            kept[label] = values[0]
    return kept


async def _intake_resident_report(
    db: AsyncSession,
    request_data: ServiceRequestCreate,
    *,
    source: str,
    notify_resident: bool = True,
    audit_extra: Optional[dict] = None,
):
    """Everything between "a resident's report arrived" and "it is saved".

    Shared by the portal and the GeoReport v2 route so both apply the same
    location rule, moderation, photo redaction, road redirects, routing and
    post-creation pipeline. Raises HTTPException for anything the submitter
    must fix; the caller's route class decides how the error is shaped.
    """
    from app.core.sanitize import sanitize_for_log
    logger.info(f"[CREATE REQUEST] Received: service_code={sanitize_for_log(request_data.service_code)}")
    
    # Validate service code
    result = await db.execute(
        select(ServiceDefinition).where(
            ServiceDefinition.service_code == request_data.service_code,
            ServiceDefinition.is_active == True
        )
    )
    service = result.scalar_one_or_none()
    
    if not service:
        # A submitter's mistake (the caller gets a 400), not a server fault:
        # warning, so Sentry's error feed stays for things that are broken.
        logger.warning(f"[CREATE REQUEST] Invalid service code: {sanitize_for_log(request_data.service_code)}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid service code: {request_data.service_code}"
        )

    # The category's location rule, before photos or moderation do any work:
    # refused if it needs a location and has none, dropped if it collects none.
    from app.services import location_policy
    try:
        request_data.address, request_data.lat, request_data.long = location_policy.apply(
            service.location_mode, request_data.address, request_data.lat, request_data.long)
    except location_policy.LocationMissing as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if location_policy.normalise_mode(service.location_mode) == location_policy.HIDDEN:
        # A matched asset is a position too (and its properties can name one).
        request_data.matched_asset = None

    # Content moderation: reject explicit/abusive text or images before the
    # report is created. Text uses better-profanity plus the cloud text moderator
    # when configured; images use the cloud image moderator when configured.
    # Mild profanity is allowed through (flagged later for staff) so legitimate
    # angry reports still go through.
    from app.services.content_moderation import screen_text
    if (await screen_text(request_data.description or "")).should_block:
        logger.info("[CREATE REQUEST] blocked: explicit/abusive description")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your report contains explicit or abusive language and can't be submitted. "
                   "Describe the issue without offensive language and submit again.",
        )

    # Screening and redaction are one step because they are one question asked
    # of the same bytes: Vision answers SafeSearch, faces and text as features of
    # a single annotate call, so folding them halves the round trips a resident
    # waits through. AWS and Azure expose these as separate APIs and fall back to
    # running the two passes in sequence, with identical behaviour either way.
    #
    # The blur is destructive and happens before anything is written -- see
    # image_redaction -- so no unredacted copy exists to leak through the
    # Open311 API, the research export or a public-records response. The EXIF block goes
    # too, which is the larger privacy win and costs nothing.
    # Photos the resident's browser already had screened at pick time arrive as
    # handles and are redeemed here without touching Vision again -- see
    # photo_handles. Everything else (an Open311 client posting base64, a
    # connector posting a hosted URL) still goes down the inline path below,
    # unchanged.
    from app.services import image_redaction, photo_handles
    resolved = await photo_handles.resolve(db, request_data.media_urls)
    if resolved.stale:
        # The handle expired or was already spent, and its bytes were never
        # kept, so the server cannot fall back on its own. Say so precisely
        # enough that the client can resubmit those photos inline -- it still
        # holds them. Dropping them silently is the one outcome the resident
        # would never notice.
        logger.info("[CREATE REQUEST] %d stale photo handle(s); asking client to resend",
                    len(resolved.stale))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "stale_photo_handles",
                "handles": resolved.stale,
                "message": "Your photos took too long to attach. Submit again.",
            },
        )
    if resolved.blocked:
        logger.info("[CREATE REQUEST] blocked: explicit image (screened at pick time)")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One of your photos appears to contain explicit or graphic content and "
                   "can't be submitted. Remove it and submit again.",
        )

    # A hosted photo (an Open311 client's media_url) is never fetched here, so
    # nothing screened or blurred it: it waits for staff like any photo we
    # could not clear. The portal refuses links before this point.
    hosted = [(slot, value) for slot, value in resolved.inline if _is_hosted_media(value)]
    resolved.inline = [(slot, value) for slot, value in resolved.inline
                       if not _is_hosted_media(value)]

    inline_media = [value for _, value in resolved.inline]
    photo_markers = await asyncio.to_thread(_photo_markers, resolved, inline_media)
    verdict, redacted = await image_redaction.screen_and_redact(inline_media)
    if verdict.should_block:
        logger.info("[CREATE REQUEST] blocked: explicit image")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One of your photos appears to contain explicit or graphic content and "
                   "can't be submitted. Remove it and submit again.",
        )

    # Rebuild the resident's ordering. Both halves say which submitted slot they
    # came from -- the screened half from its handle's position, the inline half
    # from BatchResult.kept -- because once a photo can be WITHHELD the inline
    # results are no longer positionally aligned with what went in. Pairing them
    # up by position instead would slide a later photo into an earlier one's
    # place, which on a report carrying a "before" and an "after" swaps what
    # each of them means.
    slots = dict(resolved.screened)
    for out_index, src_index in enumerate(redacted.kept):
        if src_index < len(resolved.inline):
            slots[resolved.inline[src_index][0]] = redacted.media[out_index]
    request_data.media_urls = [slots[i] for i in sorted(slots)]
    photo_markers = _place_markers(photo_markers, slots)

    # Photos the detector could not clear. They are NOT put in media_urls -- see
    # ServiceRequest.media_pending_review -- so no public surface can render one
    # by forgetting a filter, and the report itself still goes through.
    pending_review = [p for p in (list(resolved.withheld) + list(redacted.withheld)
                                  + [{"media": value, "reason": "not-inline-image"}
                                     for _, value in hosted])
                      if p.get("media")]
    if pending_review:
        logger.warning("[CREATE REQUEST] %d photo(s) held for staff review: %s",
                       len(pending_review),
                       ", ".join(sorted({p.get("reason", "") for p in pending_review})))

    faces = redacted.faces + resolved.faces
    plates = redacted.plates + resolved.plates
    if faces or plates:
        logger.info("[CREATE REQUEST] redacted %d face(s), %d plate(s)", faces, plates)

    # Jurisdiction check. This used to live only in the resident portal's
    # JavaScript, so a report POSTed straight at this endpoint ignored road
    # rules entirely. Evaluating here means every intake path agrees, and the
    # redirect is recorded so the town can count how often it happens.
    decision = await road_blocking.evaluate(db, service, request_data.lat, request_data.long)
    if decision.blocked:
        await road_blocking.record(db, decision, service, request_data.lat, request_data.long)
        logger.info(
            "[CREATE REQUEST] redirected to %s (%s)", decision.jurisdiction, decision.block_type
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "redirected",
                "jurisdiction": decision.jurisdiction,
                "message": decision.message,
                "message_is_default": decision.message_is_default,
                "contacts": decision.contacts,
                "road": decision.road_name,
            },
        )

    # Auto-assignment based on service routing config
    assigned_department_id, assigned_to, routing_rule = await _resolve_assignment(db, service)
    audit_extra = {**(audit_extra or {}),
                   "routing": _routing_audit(assigned_department_id, assigned_to, routing_rule)}
    if photo_markers:
        audit_extra["photo_ai_markers"] = photo_markers

    # Create request with auto-assignment
    service_request = ServiceRequest(
        service_request_id=generate_request_id(),
        service_code=request_data.service_code,
        service_name=service.service_name,
        description=request_data.description,
        address=request_data.address,
        lat=request_data.lat,
        long=request_data.long,
        first_name=request_data.first_name,
        last_name=request_data.last_name,
        email=request_data.email,
        phone=request_data.phone,
        preferred_language=request_data.preferred_language or "en",  # Capture user's UI language
        media_urls=request_data.media_urls[:3] if request_data.media_urls else [],  # Limit to 3 photos
        media_pending_review=pending_review[:3],
        matched_asset=request_data.matched_asset,
        # Which parcel / zone it fell in, snapshotted now: the GIS history.
        gis_context=await gis_layers.context_for_point(
            db, request_data.lat, request_data.long, request_data.service_code),
        is_public=await resolve_is_public(db, request_data.is_public),
        custom_fields=request_data.custom_fields,
        source=source,
        assigned_department_id=assigned_department_id,
        assigned_to=assigned_to
    )

    db.add(service_request)
    await db.commit()
    await db.refresh(service_request)

    # Run the shared post-creation pipeline (audit, AI triage, govtech push,
    # resident confirmation, department notification).
    await _finalize_new_request(
        db, service_request, assigned_department_id,
        actor_type="resident", actor_name="Resident", notify_resident=notify_resident,
        audit_extra=audit_extra,
    )

    return service_request


# Who may be handed a request: the roles that can open the staff dashboard.
ASSIGNABLE_ROLES = ("staff", "admin")


async def _is_department_member(db: AsyncSession, user_id, department_id) -> bool:
    row = (await db.execute(
        select(user_departments.c.user_id)
        .where(user_departments.c.user_id == user_id)
        .where(user_departments.c.department_id == department_id)
    )).scalar_one_or_none()
    return row is not None


async def _resolve_assignment(db: AsyncSession, service: ServiceDefinition):
    """Resolve (assigned_department_id, assigned_to, rule) from a service's
    routing config. Shared by resident and manual intake so both route
    identically.

    `rule` names what made the choice, for the "submitted" audit row:
    "routing_rule_staff" when the category's specific-staff list supplied an
    assignee, else "category_department" when only the category's department
    did, else "none".

    The category's department is used only while it is active; a retired one
    leaves the request unrouted (triage) rather than filed somewhere nobody
    watches. The specific-staff list is read in its saved order and the first
    person who can actually work the request gets it: an active staff member or
    administrator, and a member of the department when there is one. It used to
    be `staff_ids[0]` unconditionally, so a deactivated first pick -- or a
    researcher account -- silently swallowed every new report.
    """
    assigned_department_id = service.assigned_department_id
    if assigned_department_id is not None:
        dept = (await db.execute(
            select(Department).where(Department.id == assigned_department_id)
        )).scalar_one_or_none()
        if dept is None or dept.is_active is False:
            assigned_department_id = None

    assigned_to = None
    config = service.routing_config or {}
    staff_ids = config.get('staff_ids') or []
    if config.get('route_to') == 'specific_staff' and staff_ids:
        users = (await db.execute(
            select(User).where(User.id.in_(staff_ids))
        )).scalars().all()
        by_id = {u.id: u for u in users}
        for staff_id in staff_ids:
            staff = by_id.get(staff_id)
            if staff is None or staff.is_active is False or staff.role not in ASSIGNABLE_ROLES:
                continue
            if assigned_department_id is not None and not await _is_department_member(
                    db, staff.id, assigned_department_id):
                continue
            assigned_to = staff.username
            break

    if assigned_to:
        rule = "routing_rule_staff"
    elif assigned_department_id is not None:
        rule = "category_department"
    else:
        rule = "none"
    return assigned_department_id, assigned_to, rule


def _routing_audit(assigned_department_id, assigned_to, rule) -> dict:
    """The initial routing, for the "submitted" audit row's extra_data. Staff
    side only: the public audit log allow-lists extra_data (see
    _public_audit_extra), so none of this reaches a resident."""
    return {
        "assigned_department_id": assigned_department_id,
        "assigned_to": assigned_to,
        "rule": rule,
    }


async def _finalize_new_request(
    db: AsyncSession,
    service_request: ServiceRequest,
    assigned_department_id,
    *,
    actor_type: str,
    actor_name: str,
    notify_resident: bool,
    audit_extra: Optional[dict] = None,
):
    """Post-creation pipeline shared by resident and manual intake: audit log,
    AI triage, govtech push, resident confirmation, and department notification.

    `notify_resident` is False when no real resident email exists (e.g. a phone
    caller who didn't leave one) so we never email a placeholder address.
    """
    # Always-on text moderation of the public description (works with or without
    # AI). Never blocks intake — flags for staff review; the AI photo/text
    # assessment folds in later (analyze_request) when a provider is configured.
    try:
        import asyncio
        from app.services.content_moderation import scan_text
        # Off the loop: CPU-bound and linear in the text (see screen_text).
        mod = await asyncio.to_thread(scan_text, service_request.description or "")
        if mod.flagged:
            service_request.flagged = True
            service_request.flag_reason = mod.reason()[:255]
    except Exception:
        logger.warning("[Moderation] description scan failed", exc_info=True)

    audit_entry = RequestAuditLog(
        service_request_id=service_request.id,
        action="submitted",
        new_value="open",
        actor_type=actor_type,
        actor_name=actor_name,
        extra_data=audit_extra,
    )
    db.add(audit_entry)
    await db.commit()

    # Everything from here is follow-up work on a report that is already saved.
    # It is enqueued rather than called, so an unreachable broker costs a
    # notification and a line in the log instead of answering "we could not
    # take your report" for a report that is in the database.
    from app.tasks.service_requests import analyze_request, send_branded_notification, send_department_notification
    # AI triage / priority — same as a resident submission
    enqueue(analyze_request, service_request.id)

    # Push to any connected govtech platforms (Accela, Tyler, CivicPlus, etc.).
    # Triage finishing sends it (sync_after_triage), so the first push carries
    # the triaged priority. This delayed push is the safety net for a slow or
    # failing AI provider: a report reaches the town's system within
    # TRIAGE_GRACE_SECONDS regardless. Whichever runs second finds it linked.
    from app.tasks.integrations import push_request_to_integrations, TRIAGE_GRACE_SECONDS
    enqueue_later(push_request_to_integrations, TRIAGE_GRACE_SECONDS, service_request.id)

    # Send branded confirmation only when we have a real resident email
    if notify_resident:
        enqueue(send_branded_notification, service_request.id, "confirmation")

    # Notify staff about the new request — always enqueued, never gated on the
    # department having a routing_email. The worker resolves who to tell from
    # the request itself (assignee → department staff → admins) and applies each
    # person's Notification Settings; routing_email is only the no-recipients
    # archive fallback. The old gate (`if dept.routing_email`) meant a town that
    # never filled that field in — most of them — notified nobody, and the
    # preference toggles were never even consulted.
    routing_email = None
    if assigned_department_id:
        dept_result = await db.execute(
            select(Department).where(Department.id == assigned_department_id)
        )
        dept = dept_result.scalar_one_or_none()
        routing_email = (dept.routing_email or None) if dept else None
    enqueue(send_department_notification, service_request.id, routing_email)


@router.get("/staff/requests", response_model=List[ServiceRequestResponse])
async def list_requests(
    response: Response,
    status_filter: Optional[str] = Query(
        None, alias="status", description="Filter by status (comma-delimited, e.g. open,closed)"),
    service_code: Optional[str] = Query(
        None, description="Filter by service code (comma-delimited)"),
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    include_deleted: bool = False,
    limit: int = Query(STAFF_LIST_DEFAULT, ge=1, le=STAFF_LIST_MAX),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """List service requests with staff fields (staff only, own departments).

    This was `GET /requests.json` until that path became the public GeoReport
    v2 list. The staff app reads reporter contact details and triage fields
    from here, so it is a separate, staff-only route.

    Open and in-progress requests come first, then closed ones, newest first
    within each, up to `limit`. It was a silent 100: the dashboard loads this
    once, so from the 101st report on, older open work vanished from every
    queue with nothing saying so. X-Total-Count says how many matched, and
    X-Truncated is set when the list was cut.
    """
    from sqlalchemy import case
    from sqlalchemy.orm import defer
    query = select(ServiceRequest).options(
        # Not in the list response; photos are base64 and would be read for
        # every row only to be dropped. ai_analysis IS in the list response
        # (ServiceRequestResponse): deferring it made serialisation lazy-load it
        # outside the session and the whole list answered 500 once any row had
        # an analysis (tests/test_staff_list_columns.py).
        defer(ServiceRequest.media_urls),
        defer(ServiceRequest.gis_context),
    ).order_by(case((ServiceRequest.status == "closed", 1), else_=0),
               ServiceRequest.requested_datetime.desc())
    
    # Filter out deleted unless admin requests them
    if not include_deleted or current_user.role != "admin":
        query = query.where(ServiceRequest.deleted_at.is_(None))

    # Department scoping: a non-admin staffer sees only requests routed to a
    # department they belong to, or assigned to them by name — plus unrouted
    # requests (no department yet), which still need someone to triage. Admins
    # see everything.
    # One definition, shared with every by-id endpoint (app/api/scoping.py).
    # It was inlined here, which is how the by-id endpoints ended up with no
    # scoping at all and nothing noticed.
    for clause in await department_scope_filters(db, current_user):
        query = query.where(clause)

    statuses = validated_statuses(status_filter)
    if statuses:
        query = query.where(ServiceRequest.status.in_(statuses))

    service_codes = parse_csv_filter(service_code)
    if service_codes:
        query = query.where(ServiceRequest.service_code.in_(service_codes))


    if start_date:
        query = query.where(ServiceRequest.requested_datetime >= start_date)
    
    if end_date:
        query = query.where(ServiceRequest.requested_datetime <= end_date)
    
    from sqlalchemy import func
    total = (await db.execute(select(func.count()).select_from(query.order_by(None).subquery()))).scalar() or 0
    result = await db.execute(query.limit(limit))
    rows = result.scalars().all()
    response.headers["X-Total-Count"] = str(total)
    if total > len(rows):
        response.headers["X-Truncated"] = "1"
    return rows


@router.get("/staff/requests/{request_id}", response_model=ServiceRequestDetailResponse)
async def get_request(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Get service request details (staff only, own departments)

    This response carries the reporter's first name, last name, email, phone,
    the staff notes and the moderation flag reason. Every request id is printed
    on the public map, so without the department scope any staffer could read
    an id off the map and pull the full PII of a Police complaint.
    """
    request = await scoped_request(
        db, current_user,
        service_request_id=request_id,
        options=(selectinload(ServiceRequest.assigned_department),),
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    # Which external systems this record actually exists in. Drives whether the
    # "Refresh work order" button is offered at all: with no link there is
    # nothing to pull, and the refresh endpoint's own answer is "This request
    # isn't linked to any external platform."
    #
    # Set on the ORM instance rather than built into a dict, so the response
    # model keeps reading every other field straight off the row.
    await _decorate_detail(db, request)
    return request


async def _decorate_detail(db: AsyncSession, request: ServiceRequest) -> None:
    """Computed facts every staff detail response carries. Never raises.

    Set on the ORM instance (not stored), on every route that returns the
    detail schema -- the panel replaces its copy with the response after an
    edit, so a fact only the GET set would vanish the moment staff saved.
    """
    request.external_links = await _linked_platforms(db, request.id)
    request.sla_due_datetime = None
    request.sla_state = None
    try:
        from datetime import timedelta
        from app.services import sla
        hours = (await db.execute(
            select(ServiceDefinition.sla_hours).where(ServiceDefinition.service_code == request.service_code)
        )).scalar_one_or_none()
        if hours and hours > 0 and request.requested_datetime:
            # A reopened request keeps its old closed_datetime; it is open again.
            closed_at = request.closed_datetime if request.status == "closed" else None
            state = sla.classify(request.requested_datetime, closed_at, hours)
            if state != "no_sla":
                request.sla_due_datetime = request.requested_datetime + timedelta(hours=hours)
                request.sla_state = state
    except Exception as exc:
        logger.warning("Could not compute SLA for %s: %s", request.service_request_id, exc)


async def _linked_platforms(db: AsyncSession, service_request_id: int) -> List[str]:
    """Display names of the platforms this request is linked to. Never raises.

    A failure here must not take down the request detail view -- the links are
    a nicety and the report is the point.
    """
    try:
        from app.models import IntegrationConfig, IntegrationLink

        result = await db.execute(
            select(IntegrationConfig.platform, IntegrationConfig.display_name)
            .join(IntegrationLink, IntegrationLink.integration_id == IntegrationConfig.id)
            .where(IntegrationLink.service_request_id == service_request_id)
        )
        return sorted({(row[1] or row[0]) for row in result.all()})
    except Exception as exc:
        logger.warning("Could not read integration links: %s", exc)
        return []


@router.put("/requests/{request_id}/status", response_model=ServiceRequestDetailResponse)
async def update_request_status(
    request_id: str,
    update_data: ServiceRequestUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Update service request status (staff only, own departments)"""
    request = await scoped_request(
        db, current_user,
        service_request_id=request_id,
        options=(selectinload(ServiceRequest.assigned_department),),
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    update_dict = update_data.model_dump(exclude_unset=True)
    
    # Restrict flagged (legal hold) to admin only
    if "flagged" in update_dict and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Only administrators can toggle legal hold status")
    if "legal_hold" in update_dict and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Only administrators can toggle legal hold status")
    
    # Track old values for audit log
    old_status = request.status
    old_department_id = request.assigned_department_id
    old_assigned_to = request.assigned_to
    old_department_name = request.assigned_department.name if request.assigned_department else None
    old_legal_hold = bool(request.legal_hold)
    old_manual_priority = getattr(request, "manual_priority_score", None)
    from app.services.priority import effective_priority
    old_priority = effective_priority(request)

    # The legal hold this endpoint sets is `legal_hold`, which retention reads.
    # `flagged` is written alongside it only so the existing admin control --
    # which posts `flagged` and renders the same field back -- keeps working
    # unchanged; the important half is that this is the ONLY path that writes
    # `legal_hold`, and it is admin-gated. The unauthenticated public-comment
    # moderation path sets `flagged` alone and can no longer create a hold.
    #
    # One direction only now. A client that still posts the legacy `flagged`
    # (an older admin console mid-rollout) is asking for a hold, so that maps to
    # `legal_hold`. A hold posted as `legal_hold` no longer sets `flagged`: that
    # column is the content screen's mark, and mirroring the hold into it made
    # every held record look moderated -- and removing a hold cleared a real
    # moderation flag.
    if "flagged" in update_dict and "legal_hold" not in update_dict:
        update_dict["legal_hold"] = update_dict.pop("flagged")

    # Assignment. Checked before anything is written, so a bad choice is a 400
    # the staffer can fix rather than a 500 or a request handed to nobody.
    #
    # An empty assignee is "unassigned" and is stored as NULL. The dashboard
    # used to send '' for that, and '' sat in the column looking like a name.
    if "assigned_to" in update_dict:
        update_dict["assigned_to"] = (update_dict["assigned_to"] or "").strip() or None
    old_assignee = old_assigned_to or None
    new_department_id = update_dict.get("assigned_department_id", old_department_id)
    new_assignee = update_dict.get("assigned_to", old_assignee)
    department_changed = (
        "assigned_department_id" in update_dict and new_department_id != old_department_id)
    assignee_changed = "assigned_to" in update_dict and new_assignee != old_assignee

    new_department = None
    assignee_user = None
    if department_changed and new_department_id is not None:
        new_department = await _check_department(db, new_department_id)
    if assignee_changed and new_assignee:
        assignee_user = await _check_assignee(db, new_assignee)
    # Decision: an assignee must belong to the request's department. When the
    # department or the assignee changes and the resulting pair does not fit,
    # the update is refused (400) rather than silently unassigning: dropping
    # the person would be a second change the staffer never asked for, and the
    # dashboard only ever offers members of the chosen department anyway. A
    # request with no department may go to any active staff member. A pair
    # that was already stored is left alone -- only a change is checked.
    if (department_changed or assignee_changed) and new_department_id is not None and new_assignee:
        if assignee_user is None:
            assignee_user = (await db.execute(
                select(User).where(User.username == new_assignee)
            )).scalar_one_or_none()
        if assignee_user is None or not await _is_department_member(
                db, assignee_user.id, new_department_id):
            if new_department is None:
                new_department = (await db.execute(
                    select(Department).where(Department.id == new_department_id)
                )).scalar_one_or_none()
            dept_label = new_department.name if new_department else "that department"
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"{new_assignee} isn't a member of {dept_label}. Choose someone "
                    "from that department, or leave the request unassigned."
                ),
            )
    
    # A routed request keeps a department. Taking it away left the request in
    # nobody's list -- staff see only their departments' requests -- so it is
    # moved to another department instead, never to none. (An old request
    # that never had one can still be given one.)
    if ("assigned_department_id" in update_dict and update_dict["assigned_department_id"] is None
            and old_department_id is not None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A request needs a department. Choose the department it should go to.",
        )

    for field, value in update_dict.items():
        # A null used to be skipped for EVERY field, so "Department..." (i.e.
        # un-route this, nobody owns it yet) returned 200 and changed nothing,
        # with no audit entry -- the staffer watched the dropdown snap back and
        # had no way to undo a misrouting. These two fields are assignments, and
        # "nobody" is a legitimate value for an assignment; the rest keep
        # skipping nulls, because a null status or a null enum is a malformed
        # update rather than an instruction.
        #
        # The frontend half is still open: StaffDashboard.tsx sends `?? undefined`
        # for assigned_department_id, so the field never leaves the browser and
        # `exclude_unset=True` drops it here. Whoever merges the frontend branch
        # needs to send an explicit null. The backend no longer refuses it.
        if value is None and field not in CLEARABLE_ASSIGNMENT_FIELDS:
            continue
        if value is not None:
            if field == "status":
                value = value.value
                if value == "closed" and request.status != "closed":
                    request.closed_datetime = datetime.now(timezone.utc)
            elif field == "closed_substatus":
                value = value.value  # Convert enum to string
            # Special handling for boolean flagged field
            if field == "flagged":
                logger.debug(f"[LEGAL HOLD] Setting flagged from {request.flagged} to {value} for request {request.service_request_id}")
        setattr(request, field, value)

    # Reopened: the closure belongs to the closing that no longer stands. Left
    # in place, the public list kept showing the old closing message, and a
    # later close with no new message re-sent it to the resident.
    if request.status != "closed" and old_status == "closed":
        for field in ("closed_datetime", "closed_substatus", "completion_message"):
            if field not in update_dict:
                setattr(request, field, None)

    request.updated_datetime = datetime.now(timezone.utc)
    
    # Force flush to ensure changes are written
    await db.flush()
    await db.commit()
    
    # Create audit log entries for changes
    # Status change
    if "status" in update_dict and update_dict["status"] and update_dict["status"].value != old_status:
        new_status = update_dict["status"].value
        extra_data = None
        if new_status == "closed" and "closed_substatus" in update_dict:
            extra_data = {
                "substatus": update_dict["closed_substatus"].value if update_dict["closed_substatus"] else None,
                "completion_message": update_dict.get("completion_message")
            }
        audit_entry = RequestAuditLog(
            service_request_id=request.id,
            action="status_change",
            old_value=old_status,
            new_value=new_status,
            actor_type="staff",
            actor_name=current_user.username,
            extra_data=extra_data
        )
        db.add(audit_entry)
    
    # Department assignment change
    if "assigned_department_id" in update_dict and update_dict["assigned_department_id"] != old_department_id:
        new_dept_id = update_dict["assigned_department_id"]
        new_dept_name = None
        if new_dept_id:
            dept_result = await db.execute(select(Department).where(Department.id == new_dept_id))
            new_dept = dept_result.scalar_one_or_none()
            new_dept_name = new_dept.name if new_dept else str(new_dept_id)
        audit_entry = RequestAuditLog(
            service_request_id=request.id,
            action="department_assigned",
            old_value=old_department_name,
            new_value=new_dept_name,
            actor_type="staff",
            actor_name=current_user.username
        )
        db.add(audit_entry)
    
    # Staff assignment change, unassigning included (new_value None): who took
    # a request off someone's plate matters as much as who put it there.
    if assignee_changed:
        db.add(RequestAuditLog(
            service_request_id=request.id,
            action="staff_assigned",
            old_value=old_assignee,
            new_value=new_assignee,
            actor_type="staff",
            actor_name=current_user.username
        ))
    
    # Legal hold change
    if "legal_hold" in update_dict and bool(update_dict["legal_hold"]) != old_legal_hold:
        audit_entry = RequestAuditLog(
            service_request_id=request.id,
            action="legal_hold",
            old_value="enabled" if old_legal_hold else "disabled",
            new_value="enabled" if update_dict["legal_hold"] else "disabled",
            actor_type="admin",
            actor_name=current_user.username
        )
        db.add(audit_entry)

    # Priority set by staff. It changes what crews and connected systems sort
    # by, so it is recorded like any other assignment.
    priority_changed = effective_priority(request) != old_priority
    if "manual_priority_score" in update_dict and request.manual_priority_score != old_manual_priority:
        db.add(RequestAuditLog(
            service_request_id=request.id,
            action="priority_changed",
            old_value=f"{old_priority:g}",
            new_value=f"{effective_priority(request):g}",
            actor_type="staff",
            actor_name=current_user.username,
        ))

    await db.commit()

    if priority_changed:
        from app.tasks.integrations import push_priority_to_integrations
        enqueue(push_priority_to_integrations, request.id)

    # Reassignment tells whoever now has the request: the new assignee, or the
    # new department's staff when nobody in particular is named. The actor is
    # skipped and each person's Notification Settings apply (the worker does
    # both). Taking someone off a request notifies nobody, and residents are
    # never told about internal reassignment.
    assignment_notified = bool((assignee_changed and new_assignee) or (
        department_changed and new_department_id is not None and not new_assignee))
    if assignment_notified:
        from app.tasks.service_requests import notify_staff_of_assignment
        enqueue(notify_staff_of_assignment, request.id, actor=current_user.username)
    
    # Send notification if status changed
    if "status" in update_dict and update_dict["status"] and update_dict["status"].value != old_status:
        # Enqueued, not called: the status change and its audit entry are
        # committed above. A broker outage must not roll a completed update
        # back into an error, because the staffer's next move is to set the
        # status again and the resident gets two "your report is closed"
        # emails when the queue recovers.
        from app.tasks.service_requests import send_branded_notification, notify_staff_of_activity
        enqueue(
            send_branded_notification,
            request.id,
            "status_update",
            old_status=old_status,
            completion_message=update_dict.get("completion_message")
        )

        # Notify assigned staff / department (respects each user's preferences).
        # Not when this same save reassigned it: the assignment email above
        # already goes to the same people, and a second one for one save is
        # noise they learn to ignore.
        if not assignment_notified:
            enqueue(notify_staff_of_activity, request.id, "status_changes", actor=current_user.username)

        # Mirror the status change to linked govtech platforms
        from app.tasks.integrations import push_status_to_integrations
        enqueue(push_status_to_integrations, request.id, notes=update_dict.get("completion_message"))
    
    # Reload with relationship for response
    await db.refresh(request)
    # Reload the relationship if department was set
    if request.assigned_department_id:
        await db.refresh(request, ['assigned_department'])
    else:
        # The session does not expire on commit, so a cleared department would
        # otherwise come back in the response still naming the old one.
        request.assigned_department = None
    await _decorate_detail(db, request)
    return request


@router.patch("/requests/{request_id}/public-archive", response_model=ServiceRequestDetailResponse)
async def set_public_archived(
    request_id: str,
    payload: PublicArchiveUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Take one report off the public tracker and map, or put it back (staff).

    Nothing is deleted, redacted or hidden from staff, and the resident's
    tracking link keeps working — this only decides whether the report appears
    in public listings. Staff role, not admin: deciding that a report closed
    last spring no longer needs to be on the map is routine clerk work, not the
    legal-hold sort of decision.

    Never touches `is_public`. That is the resident's answer to a different
    question, and a report they asked to keep unlisted stays unlisted whatever
    is done here.
    """
    # include_deleted: a report can be soft-deleted and still be sitting on the
    # public map from before, and taking it off is the one thing left to do
    # about that. Refusing because it is deleted leaves it published.
    request = await scoped_request(
        db, current_user,
        service_request_id=request_id,
        include_deleted=True,
        options=(selectinload(ServiceRequest.assigned_department),),
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")

    was_archived = bool(request.public_archived)
    if was_archived == payload.public_archived:
        await _decorate_detail(db, request)
        return request  # no change, no audit noise

    request.public_archived = payload.public_archived
    request.updated_datetime = datetime.now(timezone.utc)

    # Who did what, on the same tamper-evident chain as every other change to
    # this report, so "why did this drop off the map" has an answer.
    db.add(RequestAuditLog(
        service_request_id=request.id,
        action="public_archive",
        old_value="archived" if was_archived else "listed",
        new_value="archived" if payload.public_archived else "listed",
        actor_type="admin" if current_user.role == "admin" else "staff",
        actor_name=current_user.username,
    ))

    await db.commit()
    await db.refresh(request)
    if request.assigned_department_id:
        await db.refresh(request, ['assigned_department'])
    await _decorate_detail(db, request)
    return request


@router.post("/requests/{request_id}/media/{index}/review",
             response_model=ServiceRequestDetailResponse)
async def review_withheld_photo(
    request_id: str,
    index: int,
    release: bool = Body(..., embed=True),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff),
):
    """Publish or discard a photo the redactor could not clear (staff).

    These arrive when the detector times out or errors, which used to mean the
    photo was published unredacted with a note in a log nobody reads. Now it
    waits here instead: `release=true` moves it into media_urls exactly as if it
    had been cleared, `release=false` deletes it.

    A human looking at the photo is the whole point -- the machine already said
    it does not know. Both outcomes are audited, because "who decided to publish
    the photo with the face in it" is a question a town will eventually be
    asked.
    """
    # Department-scoped like every other staff by-id route. This used the public
    # tracking-link rule, so a staffer in any department could publish or discard
    # another department's withheld photo -- and the response handed them that
    # report's full staff detail, reporter contact fields included.
    sr = await scoped_request(
        db, current_user, service_request_id=request_id,
        options=(selectinload(ServiceRequest.assigned_department),),
    )
    if not sr:
        raise HTTPException(status_code=404, detail="Request not found")

    pending = list(sr.media_pending_review or [])
    if index < 0 or index >= len(pending):
        raise HTTPException(status_code=404, detail="No photo awaiting review at that position")

    entry = pending.pop(index)
    markers = None
    if release:
        media = list(sr.media_urls or [])
        media.append(entry.get("media"))
        sr.media_urls = media[:3]
        # The "submitted" entry left this photo's AI marker at photo=None, as it
        # had no place in media_urls then. It has one now; the held copy is the
        # original upload, so its marker is read straight off it.
        markers = await asyncio.to_thread(_released_photo_markers, entry.get("media"), len(media))
    sr.media_pending_review = pending
    sr.updated_datetime = datetime.now(timezone.utc)

    db.add(RequestAuditLog(
        service_request_id=sr.id,
        action="withheld_photo_review",
        old_value=f"withheld:{entry.get('reason', '')}",
        new_value="released" if release else "discarded",
        actor_type="admin" if current_user.role == "admin" else "staff",
        actor_name=current_user.username,
        extra_data={"photo_ai_markers": markers} if markers else None,
    ))

    await db.commit()
    await db.refresh(sr)
    if sr.assigned_department_id:
        await db.refresh(sr, ['assigned_department'])
    await _decorate_detail(db, sr)
    return sr


@router.post("/requests/manual", response_model=ServiceRequestResponse, status_code=status.HTTP_201_CREATED)
async def create_manual_intake(
    intake_data: ManualIntakeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Create a request from manual intake (phone, walk-in, email, other) — staff only.

    Runs the exact same pipeline as a resident submission (assignment, AI triage,
    govtech push, notifications). Resident contact fields are optional; the
    caller is emailed a confirmation only if they actually provided an address
    and the clerk left `send_confirmation` on. The clerk may also choose the
    department, assignee and priority and leave an internal note; anything left
    out is decided exactly as it would be for a resident submission.
    """
    # Validate service code
    result = await db.execute(
        select(ServiceDefinition).where(
            ServiceDefinition.service_code == intake_data.service_code,
            ServiceDefinition.is_active == True
        )
    )
    service = result.scalar_one_or_none()
    if not service:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid service code"
        )

    # A clerk may not have a location yet, so "required" is not enforced here;
    # a category that collects no location still drops one.
    from app.services import location_policy
    intake_data.address, intake_data.lat, intake_data.long = location_policy.apply(
        service.location_mode, intake_data.address, intake_data.lat, intake_data.long,
        enforce_required=False)
    if location_policy.normalise_mode(service.location_mode) == location_policy.HIDDEN \
            and hasattr(intake_data, "matched_asset"):
        intake_data.matched_asset = None

    # Same jurisdiction rules as a resident submission, but a staffer may
    # knowingly override them. A clerk on the phone can see that the caller is
    # describing a county road and still decide to log it -- because the caller
    # is elderly, because the town has agreed to forward these, because it is
    # faster than explaining. Refusing them would just push the work into a
    # notepad. Residents get no override; staff exercising judgement is the
    # whole reason the role exists.
    #
    # Checked before any photo handle is redeemed: handles are single-use, and
    # the usual answer to this 409 is the same submission again with "Log it
    # anyway" ticked. Spending the handles first would make that second press
    # resend every photo inline for no reason.
    block = await road_blocking.evaluate(db, service, intake_data.lat, intake_data.long)
    if block.blocked and not intake_data.override_jurisdiction:
        await road_blocking.record(db, block, service, intake_data.lat, intake_data.long)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "redirected",
                "jurisdiction": block.jurisdiction,
                "message": block.message,
                "message_is_default": block.message_is_default,
                "contacts": block.contacts,
                "road": block.road_name,
                "can_override": True,
            },
        )

    # Staff choices are checked before anything is written, so a typo in a
    # username is a 400 the clerk can fix rather than a request routed nowhere.
    chosen_department_id, chosen_assignee = await _validate_intake_staff_options(db, intake_data)

    # Photos: redeemed from pick-time handles where the browser screened them,
    # redacted inline otherwise. See _redeem_intake_media.
    intake_markers: list = []
    intake_data.media_urls, intake_pending = await _redeem_intake_media(
        db, intake_data.media_urls, flagged=intake_data.media_flagged or [],
        markers=intake_markers)
    if intake_pending:
        logger.warning("[MANUAL INTAKE] %d photo(s) held for staff review", len(intake_pending))

    # Same auto-assignment/routing as a resident submission, unless the clerk
    # chose otherwise. Each choice overrides only its own half: picking a
    # department leaves the category's staff routing alone, and vice versa.
    assigned_department_id, assigned_to, routing_rule = await _resolve_assignment(db, service)
    if chosen_department_id is not None:
        assigned_department_id = chosen_department_id
    if chosen_assignee:
        assigned_to = chosen_assignee
    if chosen_department_id is not None or chosen_assignee:
        routing_rule = "intake_choice"

    # A caller may not leave an email; keep a unique placeholder for the row but
    # remember whether a real one was given so we only email real addresses.
    has_email = bool(intake_data.email)
    staff_notes = (intake_data.staff_notes or "").strip() or None

    service_request = ServiceRequest(
        service_request_id=generate_request_id(),
        service_code=intake_data.service_code,
        service_name=service.service_name,
        description=intake_data.description,
        address=intake_data.address,
        lat=intake_data.lat,
        long=intake_data.long,
        first_name=intake_data.first_name,
        last_name=intake_data.last_name,
        email=intake_data.email or f"manual-{uuid.uuid4().hex[:8]}@intake.local",
        phone=intake_data.phone,
        preferred_language=intake_data.preferred_language or "en",
        contact_opt_out=not intake_data.send_confirmation,
        media_urls=intake_data.media_urls[:3] if intake_data.media_urls else [],
        media_pending_review=intake_pending,
        matched_asset=intake_data.matched_asset,
        gis_context=await gis_layers.context_for_point(
            db, intake_data.lat, intake_data.long, intake_data.service_code),
        is_public=await resolve_is_public(db, intake_data.is_public),
        custom_fields=intake_data.custom_fields,
        source=intake_data.source.value,
        assigned_department_id=assigned_department_id,
        assigned_to=assigned_to,
        manual_priority_score=intake_data.manual_priority_score,
    )

    db.add(service_request)
    if staff_notes:
        # The clerk's note is the request's first internal comment, made the
        # way any staff comment is: by them, timestamped, in the thread staff
        # actually read. As a separate staff_notes field it printed on the
        # work order and was shown nowhere on screen.
        await db.flush()
        db.add(RequestComment(
            service_request_id=service_request.id,
            user_id=current_user.id,
            username=current_user.username,
            content=staff_notes,
            visibility="internal",
        ))
        db.add(RequestAuditLog(
            service_request_id=service_request.id,
            action="comment_added",
            new_value="internal",
            actor_type="staff",
            actor_name=current_user.username,
        ))
    await db.commit()
    await db.refresh(service_request)

    # What the clerk chose at intake, on the "submitted" audit entry. Field
    # names and routing values only: the internal note is recorded as present,
    # never quoted, because the audit trail is read more widely than the note.
    chosen_fields = [
        name for name, chosen in (
            ("assigned_department_id", chosen_department_id is not None),
            ("assigned_to", bool(chosen_assignee)),
            ("manual_priority_score", intake_data.manual_priority_score is not None),
            ("staff_notes", staff_notes is not None),
            ("send_confirmation", not intake_data.send_confirmation),
        ) if chosen
    ]
    audit_extra = {"routing": _routing_audit(assigned_department_id, assigned_to, routing_rule)}
    if intake_markers:
        audit_extra["photo_ai_markers"] = intake_markers
    if chosen_fields:
        options = {"fields": chosen_fields}
        if chosen_department_id is not None:
            options["assigned_department_id"] = chosen_department_id
        if chosen_assignee:
            options["assigned_to"] = chosen_assignee
        if intake_data.manual_priority_score is not None:
            options["manual_priority_score"] = intake_data.manual_priority_score
        if not intake_data.send_confirmation:
            options["send_confirmation"] = False
        audit_extra["intake_options"] = options

    # Attribute the submission to the staff member who took it down. The row is
    # already persisted, so a hiccup in the best-effort background pipeline
    # (AI triage, govtech push, notifications — all dispatched via the task
    # broker) must NOT fail the intake in the call taker's face. Log and return
    # the created request either way.
    try:
        await _finalize_new_request(
            db, service_request, assigned_department_id,
            actor_type="staff", actor_name=current_user.username,
            # Only a real address, and only when the clerk left the
            # confirmation on -- a caller who asked not to be contacted, or a
            # duplicate logged for the record, should not get an email.
            notify_resident=has_email and intake_data.send_confirmation,
            audit_extra=audit_extra,
        )
    except Exception:
        logger.exception(
            "Manual intake %s saved but post-creation pipeline dispatch failed",
            service_request.service_request_id,
        )

    return service_request


async def _check_department(db: AsyncSession, department_id) -> Department:
    """The department a staffer chose, or a 400 when it does not exist or was
    retired. Without this a bad id reached the foreign key and came back as an
    IntegrityError 500."""
    dept = (await db.execute(
        select(Department).where(Department.id == department_id)
    )).scalar_one_or_none()
    if dept is None or dept.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That department doesn't exist. Choose another one.",
        )
    return dept


async def _check_assignee(db: AsyncSession, username: str) -> User:
    """The staff member a request is being handed to, or a 400 when that is not
    an active staff member or administrator -- a researcher account, a
    deactivated user or a typo would otherwise receive a request nobody works."""
    user = (await db.execute(
        select(User).where(User.username == username)
    )).scalar_one_or_none()
    if user is None or user.role not in ASSIGNABLE_ROLES or user.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assign the request to an active staff member.",
        )
    return user


async def _validate_intake_staff_options(db: AsyncSession, intake_data: ManualIntakeCreate):
    """Check the department and assignee a clerk chose at intake.

    Returns (department_id or None, username or None). Raises 400 for a
    department that does not exist (or was retired) and for an assignee who is
    not an active staff member or administrator.
    """
    department_id = intake_data.assigned_department_id
    if department_id is not None:
        await _check_department(db, department_id)

    username = (intake_data.assigned_to or "").strip() or None
    if username:
        await _check_assignee(db, username)
    return department_id, username


def _is_hosted_media(value) -> bool:
    return isinstance(value, str) and value.strip().lower().startswith(("http://", "https://"))


def _photo_markers(resolved, inline_media) -> list:
    """(submitted slot, marker) for each photo carrying an AI marker: from the
    handles, which read it at pick time, and from the inline photos, read here
    before redaction strips the metadata."""
    from app.services import photo_provenance
    found = list(resolved.markers)
    for (slot, _), value in zip(resolved.inline, inline_media):
        marker = photo_provenance.read_marker_from_data_uri(value)
        if marker:
            found.append((slot, marker))
    return found


def _place_markers(found: list, slots: dict) -> list:
    """The markers for the "submitted" audit entry, each with `photo`: its
    1-based position in media_urls, so staff see it under that photo. A photo
    held for review is not in media_urls; its marker keeps photo=None.
    Staff-only: _public_audit_extra never passes this key."""
    position = {slot: i + 1 for i, slot in enumerate(sorted(slots))}
    return [{**marker, "photo": position.get(slot)} for slot, marker in found]


def _released_photo_markers(media, position: int) -> list:
    """The AI marker of a held photo staff just published, placed at its new
    1-based position in media_urls. Nothing if it fell past the 3-photo cap
    (it is not shown) or carries no marker."""
    from app.services import photo_provenance
    if position > 3:
        return []
    marker = photo_provenance.read_marker_from_data_uri(media)
    return [{**marker, "photo": position}] if marker else []


async def _redeem_intake_media(db: AsyncSession, media, flagged=(), markers=None):
    """Photos for a staff-entered request: (media_urls, media_pending_review).

    The staff form screens photos when they are picked, exactly like the
    resident form, and sends a handle for each one the screen cleared. Those
    are redeemed here without a second Vision call; anything else (a pasted
    data URI, a photo the screen could not reach) is redacted inline.

    Redaction only, never the moderation screen: this path has never
    image-moderated, and starting now would reject a clerk's own submission on
    a SafeSearch score, which is the wrong party to second-guess. That is why a
    handle that came back *blocked* is not refused the way create_request
    refuses it -- it holds no bytes, so it is named alongside the stale ones
    and the client resends that photo inline, where it is blurred like any
    other. Redaction still applies to every photo either way: a photo emailed
    in or attached from a phone call is no less likely to have a bystander in
    it, and it goes to exactly the same public places.
    """
    from app.services import image_redaction, photo_handles

    resolved = await photo_handles.resolve(db, media)
    resend = list(resolved.stale) + list(resolved.blocked_handles)
    if resend:
        logger.info("[MANUAL INTAKE] %d photo handle(s) to resend inline", len(resend))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "stale_photo_handles",
                "handles": resend,
                "message": "The photos took too long to attach. Log the request again.",
            },
        )

    found = (await asyncio.to_thread(_photo_markers, resolved, [value for _, value in resolved.inline])
             if markers is not None else [])
    redacted = await image_redaction.redact_media([value for _, value in resolved.inline])
    # Rebuild the order the photos were attached in. redact_media's early
    # returns leave `kept` empty while still returning every photo, so an empty
    # `kept` with media present means "all of them, in order".
    kept = redacted.kept or list(range(len(redacted.media)))
    slots = dict(resolved.screened)
    for out_index, src_index in enumerate(kept):
        if src_index < len(resolved.inline) and out_index < len(redacted.media):
            slots[resolved.inline[src_index][0]] = redacted.media[out_index]
    ordered = [slots[i] for i in sorted(slots)]
    if markers is not None:
        markers.extend(_place_markers(found, slots))

    # A photo the redactor could not clear is held back rather than published
    # unblurred. The clerk is a member of staff and can release it from the
    # request itself -- often immediately, since they are usually looking at it.
    pending = [p for p in (list(resolved.withheld) + list(redacted.withheld))
               if p.get("media")]

    # Photos the content screen flagged at pick time. The clerk kept them, so
    # they are not refused -- but they are not published either: redacted, then
    # held for a staff decision like any photo the redactor could not clear.
    # Without this a flagged photo went straight to the public map.
    flagged = [f for f in (flagged or []) if f][:3]
    if flagged:
        held = await image_redaction.redact_media(flagged)
        for item in (held.media or []):
            pending.append({"media": item, "reason": "content-screen"})
        pending.extend(p for p in held.withheld if p.get("media"))
    return ordered, pending[:3]


@router.delete("/requests/{request_id}")
async def delete_request(
    request_id: str,
    delete_data: ServiceRequestDelete,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Soft delete a service request with justification (staff/admin, own departments)

    `include_deleted` so an already-deleted request is answered with the "already
    deleted" 400 below rather than a 404 that reads as "no such report".
    """
    request = await scoped_request(
        db, current_user, service_request_id=request_id, include_deleted=True
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    if request.deleted_at:
        raise HTTPException(status_code=400, detail="Request already deleted")
    
    # Soft delete
    request.deleted_at = datetime.now(timezone.utc)
    request.deleted_by = current_user.username
    request.delete_justification = delete_data.justification
    request.updated_datetime = datetime.now(timezone.utc)
    
    # Add audit log entry
    audit_entry = RequestAuditLog(
        service_request_id=request.id,
        action="deleted",
        actor_type="staff",
        actor_name=current_user.username,
        new_value=delete_data.justification
    )
    db.add(audit_entry)
    
    await db.commit()
    await db.refresh(request)
    
    return {"message": "Request deleted", "request_id": request_id}


@router.post("/requests/{request_id}/restore")
async def restore_request(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Restore a soft-deleted service request (staff/admin, own departments)

    `include_deleted=True` is the entire point of this endpoint. It looked the
    request up with `direct_link_filters()`, whose `deleted_at IS NULL` clause
    excluded every row it could ever be asked about -- so restore answered 404
    unconditionally, the "is not deleted" check below was unreachable, and a
    clerk who deleted the wrong report had no way back.
    """
    request = await scoped_request(
        db, current_user, service_request_id=request_id, include_deleted=True
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    if not request.deleted_at:
        raise HTTPException(status_code=400, detail="Request is not deleted")
    
    # Restore the request
    request.deleted_at = None
    request.deleted_by = None
    request.delete_justification = None
    request.updated_datetime = datetime.now(timezone.utc)
    
    # Add audit log entry
    audit_entry = RequestAuditLog(
        service_request_id=request.id,
        action="restored",
        actor_type="staff",
        actor_name=current_user.username,
        new_value=f"Restored by {current_user.username}"
    )
    db.add(audit_entry)
    
    await db.commit()
    await db.refresh(request)
    
    return {"message": "Request restored", "request_id": request_id}


@router.post("/requests/{request_id}/accept-ai-priority")
async def accept_ai_priority(
    request_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Accept AI-suggested priority score (staff, own departments)

    `include_deleted`: triage on a restored report should not depend on whether
    it happens to have been deleted and put back.
    """
    request = await scoped_request(
        db, current_user, service_request_id=request_id, include_deleted=True
    )
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    
    # Get AI priority from stored analysis
    ai_priority = None
    if request.ai_analysis and isinstance(request.ai_analysis, dict):
        ai_priority = request.ai_analysis.get("priority_score")
    
    if ai_priority is None:
        raise HTTPException(status_code=400, detail="No AI priority score available")
    
    # Read before it is overwritten: the audit entry recorded this after the
    # assignment, so "old" always equalled "new".
    previous = request.manual_priority_score

    # Set the manual priority score to the AI suggestion
    request.manual_priority_score = float(ai_priority)
    request.updated_datetime = datetime.now(timezone.utc)
    
    # Add audit log entry
    audit_entry = RequestAuditLog(
        service_request_id=request.id,
        action="priority_accepted",
        actor_type="staff",
        actor_name=current_user.username,
        old_value=f"{previous:g}" if previous is not None else None,
        new_value=str(ai_priority)
    )
    db.add(audit_entry)
    
    await db.commit()
    await db.refresh(request)

    # Accepting confirms the score; connected systems that got the report
    # before (or without) triage are brought into line.
    from app.tasks.integrations import push_priority_to_integrations
    enqueue(push_priority_to_integrations, request.id)
    
    return {"message": "AI priority accepted", "priority_score": ai_priority}


@router.get("/requests/asset/{asset_id}/related")
async def get_asset_related_requests(
    asset_id: str,
    exclude_request_id: Optional[str] = Query(None, description="Request ID to exclude from results"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """Get all requests that matched to the same asset (staff, own departments)"""
    from sqlalchemy import text
    
    # Query using PostgreSQL JSON extraction - matched_asset->>'asset_id'
    query = select(ServiceRequest).where(
        ServiceRequest.matched_asset.isnot(None),
        ServiceRequest.deleted_at.is_(None),
        text("matched_asset->>'asset_id' = :asset_id")
    ).params(asset_id=asset_id).order_by(ServiceRequest.requested_datetime.desc())
    # Same department rule as everywhere else: "other reports about this
    # streetlight" must not become a way to read another department's queue.
    for clause in await department_scope_filters(db, current_user):
        query = query.where(clause)
    
    result = await db.execute(query)
    requests = result.scalars().all()
    
    # Filter out the excluded request and build response
    return [
        {
            "service_request_id": r.service_request_id,
            "service_name": r.service_name,
            "status": r.status,
            "requested_datetime": r.requested_datetime.isoformat() if r.requested_datetime else None,
            "address": r.address,
            "description": r.description[:100] if r.description else None,
        }
        for r in requests
        if r.service_request_id != exclude_request_id
    ]



# No staff route edits a report's location. The location is what the resident
# reported; staff correcting it would change the record of where the problem
# was said to be, and with it the parcel/zone context snapshotted at intake.


# ---------------------------------------------------------------------------
# GeoReport v2: service requests (public reads, keyed writes)
# ---------------------------------------------------------------------------
#
# Reads follow the PUBLIC LISTING rule (app/services/public_visibility.py) for
# lists AND for by-id lookups: this is a bulk machine interface, so a report a
# resident asked to keep unlisted, one staff archived, one in a hidden category
# and one that was deleted are all absent here. (The resident's own tracking
# link still works through /public/requests/{id} and tokens/{id}.json.)
#
# Nothing that is not on the public tracker is ever serialised: no reporter
# name, email or phone, no staff notes, no AI analysis or priority, no assignee
# username, no photo still held for review. The record is built field by field
# in `_spec_record`, never from the ORM row wholesale.

from datetime import timedelta  # noqa: E402
from pydantic import EmailStr  # noqa: E402

SPEC_WINDOW = timedelta(days=90)
SPEC_MAX_RESULTS = 1000
SPEC_MAX_IDS = 100
# Our three statuses on the spec's two. in_progress is being worked: "open".
SPEC_STATUS_MAP = {"open": ("open", "in_progress"), "closed": ("closed",)}


def _spec_status(value: Optional[str]) -> str:
    return "closed" if value == "closed" else "open"


def _public_media_url(r, base_url: str) -> Optional[str]:
    """The spec's single `media_url`: the report's first published photo.

    Only `media_urls` is read -- photos held for staff review live in a
    different column and never reach a public surface. Photos are stored as
    data URIs, so the URL is our own photo route rather than megabytes of
    base64 inline; a photo a client submitted as a hosted https URL is
    returned as that URL.
    """
    from urllib.parse import quote

    for index, media in enumerate(r.media_urls or []):
        if not isinstance(media, str):
            continue
        if media.startswith("https://"):
            return media
        if media.startswith("data:image/"):
            return (f"{base_url}/api/open311/v2/public/requests/"
                    f"{quote(r.service_request_id, safe='')}/media/{index}")
    return None


def _spec_record(r, sla_hours: Optional[int], base_url: str) -> dict:
    """One GeoReport v2 service request, built only from public fields."""
    expected = None
    if sla_hours and sla_hours > 0 and r.requested_datetime:
        expected = r.requested_datetime + timedelta(hours=sla_hours)
    department = getattr(r, "assigned_department", None)
    return {
        "service_request_id": r.service_request_id,
        "status": _spec_status(r.status),
        # The public completion message, the same text the public tracker
        # shows. Never staff_notes.
        "status_notes": r.completion_message if r.status == "closed" else None,
        "service_name": r.service_name,
        "service_code": r.service_code,
        "description": r.description,
        "agency_responsible": department.name if department is not None else None,
        "service_notice": None,
        "requested_datetime": open311_format.w3c(r.requested_datetime),
        "updated_datetime": open311_format.w3c(r.updated_datetime),
        "expected_datetime": open311_format.w3c(expected),
        "address": r.address,
        "address_id": None,
        "zipcode": None,
        # Same precision as the public map and /public/requests.
        "lat": r.lat,
        "long": r.long,
        "media_url": _public_media_url(r, base_url),
    }


async def _sla_hours_by_code(db: AsyncSession, codes) -> dict:
    codes = sorted({c for c in codes if c})
    if not codes:
        return {}
    rows = await db.execute(
        select(ServiceDefinition.service_code, ServiceDefinition.sla_hours)
        .where(ServiceDefinition.service_code.in_(codes))
    )
    return {code: hours for code, hours in rows.all()}


def _spec_window(start_raw: Optional[str], end_raw: Optional[str]):
    """The spec's date window: default the last 90 days, never wider than 90."""
    try:
        start = open311_format.parse_w3c(start_raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="start_date must be a W3C (ISO 8601) datetime")
    try:
        end = open311_format.parse_w3c(end_raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="end_date must be a W3C (ISO 8601) datetime")
    if start is None and end is None:
        end = datetime.now(timezone.utc)
        start = end - SPEC_WINDOW
    elif start is None:
        start = end - SPEC_WINDOW
    elif end is None:
        end = start + SPEC_WINDOW
    if start > end:
        raise HTTPException(status_code=400, detail="start_date is after end_date")
    if end - start > SPEC_WINDOW:
        raise HTTPException(status_code=400, detail="start_date and end_date may not span more than 90 days")
    return start, end


def _spec_statuses(raw: Optional[str]) -> Optional[List[str]]:
    values = parse_csv_filter(raw)
    if not values:
        return None
    unknown = [v for v in values if v not in SPEC_STATUS_MAP]
    if unknown:
        raise HTTPException(status_code=400, detail="status must be open, closed, or both (comma-delimited)")
    return sorted({s for v in values for s in SPEC_STATUS_MAP[v]})


async def _public_spec_query(db: AsyncSession):
    from app.services.public_visibility import hidden_category_codes
    settings_row = await read_settings_row(db)
    hidden_codes = await hidden_category_codes(db)
    return (
        select(ServiceRequest)
        .options(selectinload(ServiceRequest.assigned_department))
        .where(*publicly_listed_conditions(settings_row, hidden_codes))
    )


@spec_router.get("/requests.json", dependencies=[Depends(check_jurisdiction)])
@spec_router.get("/requests.xml", dependencies=[Depends(check_jurisdiction)])
async def list_requests_open311(
    request: Request,
    service_request_id: Optional[str] = Query(
        None, max_length=4000, description="Comma-delimited ids. When given, the other filters are ignored."),
    service_code: Optional[str] = Query(None, max_length=2000, description="Comma-delimited service codes"),
    start_date: Optional[str] = Query(None, max_length=64, description="W3C datetime. Default: 90 days before end_date"),
    end_date: Optional[str] = Query(None, max_length=64, description="W3C datetime. Default: now, or start_date + 90 days"),
    status_filter: Optional[str] = Query(None, alias="status", max_length=100, description="open, closed, or both"),
    db: AsyncSession = Depends(get_db),
):
    """GeoReport v2 GET Service Requests (public, no PII).

    `in_progress` is reported as `open`. The window defaults to the last 90
    days and may not exceed 90 days; at most 1000 requests are returned,
    newest first. Staff-only fields are never included.
    """
    query = await _public_spec_query(db)
    ids = parse_csv_filter(service_request_id)
    if ids:
        if len(ids) > SPEC_MAX_IDS:
            raise HTTPException(status_code=400, detail=f"At most {SPEC_MAX_IDS} service_request_id values")
        query = query.where(ServiceRequest.service_request_id.in_(ids))
    else:
        statuses = _spec_statuses(status_filter)
        if statuses:
            query = query.where(ServiceRequest.status.in_(statuses))
        codes = parse_csv_filter(service_code)
        if codes:
            query = query.where(ServiceRequest.service_code.in_(codes))
        start, end = _spec_window(start_date, end_date)
        query = query.where(ServiceRequest.requested_datetime >= start,
                            ServiceRequest.requested_datetime <= end)

    query = query.order_by(ServiceRequest.requested_datetime.desc()).limit(SPEC_MAX_RESULTS)
    rows = (await db.execute(query)).scalars().all()
    sla = await _sla_hours_by_code(db, [r.service_code for r in rows])
    base_url = str(request.base_url).rstrip("/")
    payload = [_spec_record(r, sla.get(r.service_code), base_url) for r in rows]
    return open311_format.render(request.url.path, "service_requests", payload)


@spec_router.get("/requests/{request_id}.json", dependencies=[Depends(check_jurisdiction)])
@spec_router.get("/requests/{request_id}.xml", dependencies=[Depends(check_jurisdiction)])
async def get_request_open311(request: Request, request_id: str, db: AsyncSession = Depends(get_db)):
    """GeoReport v2 GET Service Request: a one-element array (public, no PII).

    Staff read the full record at GET /staff/requests/{id}.
    """
    query = await _public_spec_query(db)
    row = (await db.execute(query.where(ServiceRequest.service_request_id == request_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Service request not found")
    sla = await _sla_hours_by_code(db, [row.service_code])
    payload = [_spec_record(row, sla.get(row.service_code), str(request.base_url).rstrip("/"))]
    return open311_format.render(request.url.path, "service_requests", payload)


# Per-field ceilings for the spec POST. The columns are wider or unbounded;
# these keep one submission from carrying a novel in a phone field.
_SPEC_FIELD_MAX = {
    "service_code": 50, "first_name": 100, "last_name": 100, "phone": 40, "email": 254,
    "address_string": 500, "address_id": 100, "zipcode": 20, "device_id": 200,
    "account_id": 200, "jurisdiction_id": 100, "api_key": 128, "lat": 40, "long": 40,
    "description": 4000, "preferred_language": 10,
}
_ATTRIBUTE_VALUE_MAX = 1000


class _Open311RequestCreate(ServiceRequestCreate):
    """The portal's create model with GeoReport v2's optional email."""
    email: Optional[EmailStr] = None


async def _read_spec_fields(request: Request) -> dict:
    """POST parameters as {name: [values]}, from form-encoded or JSON bodies.

    Form bodies are what the spec describes; JSON is accepted with the same
    field names, and `attribute` may be an object (`{"attribute": {"CODE":
    "value"}}`) as well as `attribute[CODE]` keys. `attribute[CODE][]` (a
    multivaluelist) is folded onto `attribute[CODE]`.
    """
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    fields: dict = {}

    def add(name: str, value) -> None:
        if isinstance(value, (dict, list)):
            raise HTTPException(status_code=400, detail=f"{name} must be a plain value")
        if value is None:
            return
        if name.startswith("attribute[") and name.endswith("][]"):
            name = name[:-2]
        fields.setdefault(name, []).append(value if isinstance(value, str) else str(value))

    if ctype == "application/json":
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="The request body is not valid JSON")
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="The request body must be a JSON object")
        for name, value in body.items():
            name = str(name)
            if name == "attribute" and isinstance(value, dict):
                for code, answer in value.items():
                    for item in (answer if isinstance(answer, list) else [answer]):
                        add(f"attribute[{code}]", item)
            elif isinstance(value, list):
                for item in value:
                    add(name, item)
            else:
                add(name, value)
    elif ctype in ("application/x-www-form-urlencoded", "multipart/form-data"):
        form = await request.form()
        for name, value in form.multi_items():
            if isinstance(value, str):  # files are not part of GeoReport v2
                add(name, value)
    else:
        raise HTTPException(
            status_code=400,
            detail="Send application/x-www-form-urlencoded (or application/json)",
        )
    return fields


def _first(fields: dict, name: str) -> Optional[str]:
    values = fields.get(name) or []
    value = values[0].strip() if values else ""
    if not value:
        return None
    limit = _SPEC_FIELD_MAX.get(name)
    if limit and len(value) > limit:
        raise HTTPException(status_code=400, detail=f"{name} is longer than {limit} characters")
    return value


def _spec_float(fields: dict, name: str) -> Optional[float]:
    raw = _first(fields, name)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} must be a number")
    if value != value or value in (float("inf"), float("-inf")):
        raise HTTPException(status_code=400, detail=f"{name} must be a number")
    return value


def _map_attributes(service, fields: dict) -> dict:
    """`attribute[code]` answers -> custom_fields keyed by question label.

    The portal stores answers under the question's label, so staff see one
    format whichever way the report arrived. Unknown codes, a value outside a
    list's options and a missing required answer are 400s: silently dropping
    any of them would file a report without the information the town asked
    for.
    """
    questions = {str(q["id"]): q for q in _custom_questions(service)}
    answers: dict = {}
    unknown = []
    for name, values in fields.items():
        if not (name.startswith("attribute[") and name.endswith("]")):
            continue
        code = name[len("attribute["):-1]
        question = questions.get(code)
        if question is None:
            unknown.append(code)
            continue
        values = [v.strip() for v in values if v and v.strip()]
        if any(len(v) > _ATTRIBUTE_VALUE_MAX for v in values):
            raise HTTPException(status_code=400, detail=f"attribute[{code}] is too long")
        if not values:
            continue
        options = _question_options(question)
        datatype = _QUESTION_DATATYPES.get(question.get("type"), "string")
        if datatype in ("singlevaluelist", "multivaluelist") and options:
            bad = [v for v in values if v not in options]
            if bad:
                raise HTTPException(status_code=400,
                                    detail=f"attribute[{code}] must be one of the service definition's values")
        if datatype == "multivaluelist" and options:
            answers[question["label"]] = values
        else:
            if len(values) > 1:
                raise HTTPException(status_code=400, detail=f"attribute[{code}] takes a single value")
            answers[question["label"]] = values[0]
    if unknown:
        raise HTTPException(status_code=400,
                            detail="Unknown attribute code(s) for this service: " + ", ".join(sorted(unknown)[:10]))
    missing = [code for code, q in questions.items() if q.get("required") and q["label"] not in answers]
    if missing:
        raise HTTPException(status_code=400,
                            detail="Required attribute(s) missing: " + ", ".join(f"attribute[{c}]" for c in missing))
    return answers


@spec_router.post("/requests.json", status_code=status.HTTP_201_CREATED,
                  dependencies=[Depends(check_jurisdiction)])
@spec_router.post("/requests.xml", status_code=status.HTTP_201_CREATED,
                  dependencies=[Depends(check_jurisdiction)])
async def create_request_open311(request: Request, db: AsyncSession = Depends(get_db)):
    """GeoReport v2 POST Service Request (third-party clients; api_key required).

    Form-encoded or JSON. Answers `[{"service_request_id", "service_notice",
    "account_id"}]`. Requires a valid, unrevoked `api_key` unless an admin has
    turned on anonymous Open311 submissions. The town's own portal does not
    come through here; see the first-party note above `create_request`.
    """
    from pydantic import ValidationError
    from app.services import open311_keys

    fields = await _read_spec_fields(request)
    config = await open311_keys.read_settings(db)
    if not open311_keys.jurisdiction_matches(config.jurisdiction_id, _first(fields, "jurisdiction_id")):
        raise open311_format.Open311Error(400, "jurisdiction_id is not served by this endpoint")

    presented = _first(fields, "api_key")
    key = None
    if presented:
        key = await open311_keys.authenticate(db, presented)
        if key is None:
            raise open311_format.Open311Error(403, "Invalid or revoked api_key")
        if not open311_keys.hit_key_limit(key):
            raise open311_format.Open311Error(429, "Rate limit exceeded for this api_key. Try again in a minute.",
                                              {"Retry-After": "60"})
    else:
        if not config.allow_anonymous_submissions:
            raise open311_format.Open311Error(403, "api_key is required. Contact the town to request one.")
        if not open311_keys.hit_anonymous_limit(rate_limit_key(request)):
            raise open311_format.Open311Error(429, "Rate limit exceeded. Try again in a minute.",
                                              {"Retry-After": "60"})

    service_code = _first(fields, "service_code")
    if not service_code:
        raise HTTPException(status_code=400, detail="service_code is required")
    service = (await db.execute(
        select(ServiceDefinition).where(ServiceDefinition.service_code == service_code,
                                        ServiceDefinition.is_active == True)
    )).scalar_one_or_none()
    if service is None:
        raise HTTPException(status_code=400, detail=f"Invalid service code: {service_code}")

    lat, long = _spec_float(fields, "lat"), _spec_float(fields, "long")
    if (lat is None) != (long is None):
        raise HTTPException(status_code=400, detail="lat and long must be sent together")

    address = _first(fields, "address_string")
    zipcode = _first(fields, "zipcode")
    custom_fields = _map_attributes(service, fields)
    if zipcode:
        if address and zipcode not in address:
            address = f"{address} {zipcode}"[:500]
        elif not address:
            custom_fields["ZIP code"] = zipcode

    email = _first(fields, "email")
    account_id = _first(fields, "account_id")
    _first(fields, "device_id")  # accepted and length-checked; not stored (see docs/API.md)
    media = [m.strip() for m in (fields.get("media_url") or []) if m and m.strip()][:3]
    # The resident's language, so the confirmation and updates are in it. A
    # front door filing on a resident's behalf knows it; without it, English.
    language = (_first(fields, "preferred_language") or "en").lower()
    if not re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})?", language):
        raise HTTPException(status_code=400, detail="preferred_language must be a language code such as en or es")

    try:
        request_data = _Open311RequestCreate(
            service_code=service_code,
            description=_first(fields, "description") or "",
            address=address,
            lat=lat,
            long=long,
            first_name=_first(fields, "first_name"),
            last_name=_first(fields, "last_name"),
            email=email,
            phone=_first(fields, "phone"),
            media_urls=media,
            custom_fields=custom_fields,
            is_public=True,
            preferred_language=language,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=open311_format.validation_text(exc.errors()))
    if not request_data.email:
        # Optional in GeoReport v2. A unique placeholder fills the NOT NULL
        # column, as manual intake does; no email is sent to it, and
        # resident_index ignores `.local` placeholders. Assigned after
        # validation because EmailStr refuses the reserved `.local` domain.
        request_data.email = f"open311-{uuid.uuid4().hex[:8]}@intake.local"

    audit_extra = {"channel": "open311"}
    if key is not None:
        audit_extra.update({"api_key_id": key.id, "api_key_name": key.name, "api_key_prefix": key.key_prefix})
    else:
        audit_extra["api_key_id"] = None
    if account_id:
        audit_extra["account_id"] = account_id

    created = await _intake_resident_report(
        db, request_data, source="open311", notify_resident=bool(email), audit_extra=audit_extra,
    )
    if key is not None:
        await open311_keys.touch(db, key)

    pending = getattr(created, "photos_pending_review", 0) or 0
    notice = (f"{pending} photo(s) will be published after a staff check." if pending else None)
    payload = [{
        "service_request_id": created.service_request_id,
        "service_notice": notice,
        "account_id": account_id,
    }]
    return open311_format.render(request.url.path, "service_requests", payload, status_code=201)


_PUBLIC_PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


@router.get("/public/requests/{request_id}/media/{index}")
async def get_public_request_photo(request_id: str, index: int, db: AsyncSession = Depends(get_db)):
    """One published photo of a report, as an image (public).

    The target of Open311 `media_url`. Serves only `media_urls` -- photos
    already redacted and published on the public tracker -- never a photo
    held for review. Same visibility as the public detail endpoint, which
    already returns these photos inline as base64.
    """
    import base64
    from fastapi import Response

    row = (await db.execute(
        select(ServiceRequest.media_urls).where(
            ServiceRequest.service_request_id == request_id, *direct_link_filters())
    )).first()
    media = list((row[0] if row else None) or [])
    if index < 0 or index >= len(media) or not isinstance(media[index], str):
        raise HTTPException(status_code=404, detail="Photo not found")
    value = media[index]
    if not value.startswith("data:"):
        raise HTTPException(status_code=404, detail="Photo not found")
    header, _, encoded = value.partition(",")
    mime = header[5:].split(";", 1)[0].strip().lower()
    if mime not in _PUBLIC_PHOTO_TYPES or ";base64" not in header:
        raise HTTPException(status_code=404, detail="Photo not found")
    try:
        content = base64.b64decode(encoded, validate=False)
    except Exception:
        raise HTTPException(status_code=404, detail="Photo not found")
    return Response(content=content, media_type=mime, headers={
        "Cache-Control": "public, max-age=300",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "X-Content-Type-Options": "nosniff",
    })


# Admin endpoints for Open311 keys and switches (app/api/open311_admin.py).
from app.api import open311_admin  # noqa: E402

router.include_router(open311_admin.router, prefix="/admin")

# Last, so every GeoReport v2 route declared above is copied in with its
# spec-error route class.
# ---------------------------------------------------------------------------
# Partner sharing: a read-only list of this town's public reports, for a
# partner the town has chosen to share with (a county front door, a regional
# dashboard). Two locks, both the town's: the Open311 setting
# `share_with_partners`, and a key issued with `can_read_shared`. Only what the
# public listing would show, and no personal data -- no names, emails, phones,
# notes or photos.
# ---------------------------------------------------------------------------

PARTNER_DEFAULT_DAYS = 90
PARTNER_MAX_ROWS = 1000


def _partner_record(r) -> dict:
    department = getattr(r, "assigned_department", None)
    return {
        "service_request_id": r.service_request_id,
        "service_code": r.service_code,
        "service_name": r.service_name,
        "status": r.status,
        "closed_substatus": r.closed_substatus if r.status == "closed" else None,
        "requested_datetime": open311_format.w3c(r.requested_datetime),
        "updated_datetime": open311_format.w3c(r.updated_datetime),
        "closed_datetime": open311_format.w3c(r.closed_datetime),
        "lat": r.lat,
        "long": r.long,
        "address": r.address,
        "department": department.name if department is not None else None,
    }


@router.get("/partner/requests")
async def list_partner_requests(
    request: Request,
    api_key: Optional[str] = Query(None, max_length=128),
    since: Optional[datetime] = Query(None, description="Reports filed at or after this time (ISO 8601)."),
    limit: int = Query(PARTNER_MAX_ROWS, ge=1, le=PARTNER_MAX_ROWS),
    db: AsyncSession = Depends(get_db),
):
    """Public reports, for a partner the town shares with (read key required).

    401 without a valid key, 403 `read_not_permitted` for a key issued only to
    file reports, 403 `not_shared` while the town has sharing turned off.
    """
    from app.services import open311_keys
    from app.models import SystemSettings

    presented = (api_key or request.headers.get("x-api-key") or "").strip()
    key = await open311_keys.authenticate(db, presented) if presented else None
    if key is None:
        raise HTTPException(status_code=401, detail={"error": "invalid_key"})
    if not getattr(key, "can_read_shared", False):
        raise HTTPException(status_code=403, detail={"error": "read_not_permitted"})
    if not open311_keys.hit_key_limit(key):
        raise HTTPException(status_code=429, detail={"error": "rate_limited"}, headers={"Retry-After": "60"})
    config = await open311_keys.read_settings(db)
    if not config.share_with_partners:
        raise HTTPException(status_code=403, detail={"error": "not_shared"})

    floor = since or (datetime.now(timezone.utc) - timedelta(days=PARTNER_DEFAULT_DAYS))
    if floor.tzinfo is None:
        floor = floor.replace(tzinfo=timezone.utc)
    query = (await _public_spec_query(db)).where(ServiceRequest.requested_datetime >= floor) \
        .order_by(ServiceRequest.requested_datetime.desc()).limit(limit)
    rows = (await db.execute(query)).scalars().all()
    await open311_keys.touch(db, key)
    town = (await db.execute(select(SystemSettings.township_name).limit(1))).scalar_one_or_none()
    return {"sharing": True, "town": town, "requests": [_partner_record(r) for r in rows]}


router.include_router(spec_router)
