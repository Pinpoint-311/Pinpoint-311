"""Celery tasks that sync service requests with external govtech platforms.

Flow:
  - push_request_to_integrations: fired after a request is created; pushes it
    to every enabled integration whose sync direction includes push.
  - push_status_to_integrations: fired after a status change; propagates the
    new status to every platform the request is linked to.
  - push_priority_to_integrations: fired when a report's priority changes
    (staff accept the AI's score or set their own); updates it on every linked
    platform whose connection can take a priority change.
  - sync_after_triage: fired when AI triage finishes. Sends the report to any
    platform it has not reached yet -- so the first push carries the triaged
    priority -- and updates the priority on those it already reached.
  - pull_integration_updates: Celery Beat job; polls pull-enabled platforms
    for changed records and mirrors status changes onto linked local requests.

Sync failures are logged to integration_sync_logs and never block the core
request lifecycle.
"""

from app.services.priority import effective_priority
import base64
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from contextlib import asynccontextmanager

from sqlalchemy import select, text, update

from app.core.celery_app import celery_app
from app.db.session import SessionLocal
from app.models import (
    IntegrationConfig,
    IntegrationDeadLetter,
    IntegrationLink,
    IntegrationSyncLog,
    MapLayer,
    RequestAuditLog,
    RequestComment,
    ServiceDefinition,
    ServiceRequest,
)
from app.integrations.base import PENDING_ID_PREFIX
from app.integrations.mapping import (
    clip_external_status, decide_inbound_status, local_code_for,
)
from app.services import connector_health
from app.services.circuit_breaker import CircuitOpen, guard
from app.services.connector_verification import health_key
from app.services.enqueue import enqueue
from app.tasks.service_requests import run_async

logger = logging.getLogger(__name__)

# How long a new report waits for AI triage before it is pushed anyway. Triage
# normally finishes in seconds and sends it itself (sync_after_triage); this is
# the ceiling a slow or failing AI provider can add to a report reaching the
# town's system.
TRIAGE_GRACE_SECONDS = 90

def _comment_fp(content: str) -> str:
    """Stable content fingerprint used as a fallback echo-dedup marker for
    comments whose platform returns no comment id on create."""
    # usedforsecurity=False: this is a content fingerprint for de-duplicating
    # echoed comments, not a signature or a password. Nothing trusts it, and a
    # collision costs one skipped duplicate comment. Saying so in the call is
    # better than suppressing the scanner finding elsewhere -- it is the same
    # statement, made where a reader is, and it keeps the existing fingerprints
    # valid where switching algorithm would invalidate every marker already
    # written and re-post a comment on every open integration.
    return "fp:" + hashlib.sha1(
        (content or "").strip().encode("utf-8"), usedforsecurity=False
    ).hexdigest()[:16]


def _safe_error(exc) -> str:
    """A vendor failure as it is safe to store and render.

    Every string below lands somewhere a person reads it: `integration_sync_logs
    .detail` in the Activity drawer, `integration_links.sync_error` on the
    request, `integration_configs.last_sync_error` on the card. Vendors echo the
    request back in 4xx bodies, and one of our own auth styles (generic_rest
    `auth_style=query`) puts the API key in the URL, so any of these can carry a
    credential.

    `BaseConnector._raise_for_status` already redacts the body it quotes, but
    that only covers errors this code shaped. A transport error, a JSON decode
    failure, or anything else raised inside httpx arrives here untouched --
    and `connector_health.clean_error` is the scrubber of record for exactly
    this: it strips whole URL query strings as well as `param=value` pairs, and
    it is the same function the health row and the alert email already use. One
    scrubber, every surface, rather than two that drift.
    """
    return connector_health.clean_error(exc)


# ---------------------------------------------------------------------------
# The backlog of pushes that have not landed yet
#
# A failed push wrote one row to `integration_sync_logs` and stopped. That table
# is an audit trail: nothing reads it back and nothing retries from it, so a
# report that could not reach the county during a twenty-minute vendor outage
# never arrived, and the only trace was a line in a drawer nobody opens.
#
# `integration_dead_letters` is the work still owed. A row leaves it two ways --
# the replay lands, or an administrator says it should not be sent -- and never
# by being quietly dropped, because giving up silently is the failure this
# exists to prevent. After the schedule below is exhausted the row STAYS,
# unscheduled and visible; it stops costing the vendor requests and starts
# costing somebody a decision, which is the right way round.
# ---------------------------------------------------------------------------

# Hours between attempts. Deliberately front-loaded: most vendor failures are a
# gateway blip or a deploy and clear in minutes, and the long tail is a revoked
# credential that no amount of retrying will fix.
DEAD_LETTER_BACKOFF_HOURS = (5 / 60, 15 / 60, 45 / 60, 2, 6, 12, 24, 24)
MAX_DEAD_LETTER_ATTEMPTS = len(DEAD_LETTER_BACKOFF_HOURS)


def _dead_letter_where(integration_id: int, operation: str,
                       service_request_id=None, comment_id=None):
    return [
        IntegrationDeadLetter.integration_id == integration_id,
        IntegrationDeadLetter.operation == operation,
        IntegrationDeadLetter.service_request_id.is_(None) if service_request_id is None
        else IntegrationDeadLetter.service_request_id == service_request_id,
        IntegrationDeadLetter.comment_id.is_(None) if comment_id is None
        else IntegrationDeadLetter.comment_id == comment_id,
    ]


async def _record_dead_letter(db, integration_id: int, operation: str, error,
                              *, service_request_id=None, comment_id=None,
                              payload=None) -> None:
    """Remember that this piece of work still has to go out. Never raises.

    Never raises for the same reason connector_health does not: bookkeeping that
    can break the thing it is keeping books on is worse than none. A deployment
    that has not run the migration yet has no table here, and the push path must
    degrade to the old log-only behaviour rather than turning a vendor failure
    into a task crash.
    """
    try:
        now = datetime.now(timezone.utc)
        row = (await db.execute(
            select(IntegrationDeadLetter).where(
                *_dead_letter_where(integration_id, operation, service_request_id, comment_id),
                IntegrationDeadLetter.resolved_at.is_(None),
            )
        )).scalar_one_or_none()
        if row is None:
            row = IntegrationDeadLetter(
                integration_id=integration_id,
                operation=operation,
                service_request_id=service_request_id,
                comment_id=comment_id,
                payload=payload or {},
                attempts=0,
                first_failed_at=now,
            )
            db.add(row)
        attempts = (row.attempts or 0) + 1
        row.attempts = attempts
        row.last_error = _safe_error(error)[:2000]
        row.last_attempt_at = now
        if attempts >= MAX_DEAD_LETTER_ATTEMPTS:
            # Out of automatic attempts. The row stays open and unscheduled: it
            # is now a question for a person, not a call to keep making.
            row.next_attempt_at = None
        else:
            row.next_attempt_at = now + timedelta(
                hours=DEAD_LETTER_BACKOFF_HOURS[attempts - 1])
        await db.commit()
    except Exception as exc:
        try:
            await db.rollback()
        except Exception:
            pass
        logger.warning("[Integrations] could not record the failed push for "
                       "integration %s (%s): %s", integration_id, operation,
                       connector_health.clean_error(exc))


async def _clear_dead_letter(db, integration_id: int, operation: str,
                             *, service_request_id=None, comment_id=None) -> None:
    """This work finally landed. Never raises.

    Called on every success, not only on a replay: a report that failed at 09:00
    and was pushed again by an admin pressing Sync at 09:05 is done, and leaving
    it in the backlog would have the retry loop push it a second time.
    """
    try:
        rows = (await db.execute(
            select(IntegrationDeadLetter).where(
                *_dead_letter_where(integration_id, operation, service_request_id, comment_id),
                IntegrationDeadLetter.resolved_at.is_(None),
            )
        )).scalars().all()
        if not rows:
            return
        for row in rows:
            row.resolved_at = datetime.now(timezone.utc)
            row.resolution = "succeeded"
            row.next_attempt_at = None
        await db.commit()
    except Exception as exc:
        try:
            await db.rollback()
        except Exception:
            pass
        logger.debug("[Integrations] could not close the backlog entry for "
                     "integration %s (%s): %s", integration_id, operation,
                     connector_health.clean_error(exc))


UNQUEUED_ERROR = ("The background worker could not be reached, so this was not sent. "
                  "It is retried automatically once the worker is back.")


async def record_unqueued_push(operation: str, *, request_id: Optional[int] = None,
                               comment_id: Optional[int] = None,
                               notes: Optional[str] = None) -> int:
    """A push that never reached the queue, written to the backlog.

    `enqueue()` swallows a broker error so the resident's write still succeeds
    -- correct for the record, but for a govtech push it meant the report was
    simply never sent, with no trace outside a worker log line. This records a
    backlog row per integration the push was owed to, so it shows in Failed
    syncs and the retry beat sends it once the worker is back. Never raises.
    Returns how many rows it recorded.
    """
    recorded = 0
    try:
        async with SessionLocal() as db:
            targets = []  # (integration_id, service_request_id, comment_id)
            if operation == "push" and request_id:
                sr = (await db.execute(
                    select(ServiceRequest).where(ServiceRequest.id == request_id)
                )).scalar_one_or_none()
                if not sr:
                    return 0
                integrations = (await db.execute(
                    select(IntegrationConfig).where(
                        IntegrationConfig.enabled == True,  # noqa: E712
                        IntegrationConfig.sync_direction.in_(["push", "bidirectional"]),
                    )
                )).scalars().all()
                for integration in integrations:
                    if _retired(integration) or sr.source == f"integration_{integration.platform}":
                        continue
                    targets.append((integration.id, sr.id, None))
            elif operation in ("push_status", "push_comment", "push_priority"):
                subject = request_id
                if operation == "push_comment":
                    comment = (await db.execute(
                        select(RequestComment).where(RequestComment.id == comment_id)
                    )).scalar_one_or_none()
                    if not comment or comment.visibility != "external" or comment.external_ref:
                        return 0
                    subject = comment.service_request_id
                if not subject:
                    return 0
                rows = (await db.execute(
                    select(IntegrationLink.integration_id, IntegrationConfig.platform)
                    .join(IntegrationConfig, IntegrationLink.integration_id == IntegrationConfig.id)
                    .where(IntegrationLink.service_request_id == subject,
                           IntegrationConfig.enabled == True)  # noqa: E712
                )).all()
                from app.integrations.registry import PLATFORM_CATALOG
                needed = {"push_status": "push_status", "push_priority": None}.get(operation, "comments")
                for integration_id, platform in rows:
                    # push_priority is claimed per connection (a mapped column,
                    # an update path), not per platform, so the catalog cannot
                    # say; the replay re-checks the real connector and skips
                    # the ones that cannot take it.
                    if needed is None or needed in PLATFORM_CATALOG.get(platform, {}).get("capabilities", []):
                        targets.append((integration_id, subject,
                                        comment_id if operation == "push_comment" else None))
            for integration_id, sr_id, c_id in targets:
                await _log(db, integration_id, operation, "error", UNQUEUED_ERROR)
                await _record_dead_letter(
                    db, integration_id, operation, UNQUEUED_ERROR,
                    service_request_id=sr_id, comment_id=c_id,
                    payload={"notes": notes} if notes else {},
                )
                recorded += 1
    except Exception as exc:
        logger.warning("[Integrations] could not record an unqueued %s: %s",
                       operation, connector_health.clean_error(exc))
    return recorded


def _retired(integration) -> bool:
    """Whether this stored row names a platform Pinpoint no longer connects.

    A town that configured a connector we have since removed keeps its row --
    that is their record of a decision they made, and deleting a town's data on
    their behalf is not ours to do. But every loop in this module would
    otherwise call `build_connector_for` on it, take a ValueError, and write an
    error to the sync log: once per resident report, once every fifteen minutes
    on the pull, once a night on the assets. The Activity drawer fills up with a
    failure about a connector that no longer exists and cannot be fixed.

    Skipping is silent on purpose. The admin list endpoint marks the row
    `retired` so it can say so once, in the one place somebody is looking.
    """
    from app.integrations.registry import connector_available
    return not connector_available(getattr(integration, "platform", "") or "")


def _flag(config: dict, key: str, default: bool = False) -> bool:
    """Read a boolean config value that may arrive as a string from the admin UI."""
    value = (config or {}).get(key)
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


# How far back a poll reaches beyond the last recorded sync.
#
# These timestamps are not ours and are not transactionally ordered: a vendor
# writes `updated_at` from its own clock, at the moment it edits the row, and
# makes it visible to a query some time later. A poll that asks for "everything
# after the exact instant the last one started" therefore drops records whose
# stamp falls before that instant but which only became queryable after it.
#
# Overlapping re-reads a few records every run, which costs nothing: every
# record is matched to an IntegrationLink by external id and applied only if
# something actually changed, so a replay is a no-op.
PULL_OVERLAP = timedelta(minutes=5)


def _pull_since(integration) -> Optional[datetime]:
    """The window a poll should ask the vendor for."""
    last = integration.last_sync_at
    if last is None:
        return None
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return last - PULL_OVERLAP


def _newest_change(records) -> Optional[datetime]:
    """The most recent `updated_at` in a batch, for the sync log.

    Every connector populates `ExternalRecord.updated_at` and nothing read it.
    It is reported rather than used as the watermark on purpose: a vendor whose
    clock runs fast would push the watermark into the future, and every change
    between now and then would be skipped -- a worse failure than the one being
    fixed here, and a silent one. `started_at` is a clock we own.
    """
    stamps = []
    for record in records:
        stamp = getattr(record, "updated_at", None)
        if stamp is None:
            continue
        stamps.append(stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp)
    return max(stamps) if stamps else None


_DATA_URI_RE = re.compile(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", re.DOTALL)
_EXT_BY_MIME = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


def _build_payload(sr: ServiceRequest, config: dict, dept_name: Optional[str] = None,
                   due_date: Optional[str] = None) -> dict:
    """Normalized outbound payload. PII is only included when the integration
    is explicitly configured to share it (config.share_pii). Work-order fields
    (priority, assignment, due date) are carried so a work-order management
    system can open a properly-routed work order."""
    payload = {
        "service_request_id": sr.service_request_id,
        "service_code": sr.service_code,
        "service_name": sr.service_name,
        "description": sr.description,
        "address": sr.address,
        "lat": sr.lat,
        "long": sr.long,
        "status": sr.status,
        "requested_datetime": sr.requested_datetime.isoformat() if sr.requested_datetime else None,
        # Base64 blobs are never sent inline — http(s) URLs here; embedded
        # photos go through the document-upload channel where supported
        "media_urls": [u for u in (sr.media_urls or []) if isinstance(u, str) and u.startswith("http")],
        "matched_asset": sr.matched_asset,
        "custom_fields": sr.custom_fields,
        # Work-order routing fields
        # Same priority the staff screens and the printed work order show.
        "priority": effective_priority(sr),
        "assigned_to": sr.assigned_to,
        "assigned_department": dept_name,
        # How and when it was resolved. A work order that syncs the request but
        # not its outcome leaves the external system showing an open job the
        # town closed weeks ago -- and `completion_message` is the sentence the
        # resident was actually given, which is what a county reviewing the
        # record wants to read. It was already being pushed on a status change
        # and was missing from the record itself.
        "closed_datetime": sr.closed_datetime.isoformat() if sr.closed_datetime else None,
        "closed_substatus": sr.closed_substatus,
        "completion_message": sr.completion_message,
        # Same rule as media_urls: a link, never an inline blob.
        "completion_photo_url": (
            sr.completion_photo_url
            if isinstance(sr.completion_photo_url, str) and sr.completion_photo_url.startswith("http")
            else None
        ),
        "updated_datetime": sr.updated_datetime.isoformat() if sr.updated_datetime else None,
        # Where it came from, so a platform that also feeds us can recognise
        # its own records, and what language the resident used, so whoever
        # turns up can be someone who speaks it.
        "source": sr.source,
        "preferred_language": sr.preferred_language,
    }
    # Only when there is one. Resolved by the caller from the category's SLA
    # (see `_due_date`); a category with no SLA has no deadline to send.
    #
    # The key is omitted rather than sent null, which is the whole reason the
    # old version was a bug worth fixing: it read `getattr(sr, "due_datetime",
    # None)` against a column ServiceRequest does not have, so every work order
    # Pinpoint ever opened carried `due_date: null` -- and a vendor mapping that
    # into its own due-date column has the town blanking a date the vendor set.
    # An absent key leaves the far side's value alone.
    if due_date:
        payload["due_date"] = due_date

    if _flag(config, "share_pii"):
        payload.update({
            "first_name": sr.first_name,
            "last_name": sr.last_name,
            "email": sr.email,
            "phone": sr.phone,
        })
    return payload


async def _due_date(db, sr: ServiceRequest) -> Optional[str]:
    """When the town has said this report should be finished, as ISO 8601.

    The outbound `due_date` was `getattr(sr, "due_datetime", None)` against a
    column ServiceRequest has never had. `due_datetime` exists only on the
    *inbound* ExternalRecord dataclass, where a vendor's work-order system tells
    us when it has scheduled a job -- so the field went out null on every work
    order Pinpoint has ever opened, and a work-order system handed no due date
    schedules nothing and escalates nothing.

    The town does set a deadline, once, per category: `ServiceDefinition
    .sla_hours`, documented on the column as "target hours from submission to
    closure" and already the only deadline app/services/sla.py recognises. Due
    date is that, counted from when the resident filed.

    A category with no SLA still sends nothing. SLAs are opt-in here by design,
    and inventing a deadline the town never agreed to would be worse than the
    null this replaces -- it would show up in the vendor's system as a
    commitment somebody has to answer for.
    """
    if not sr.requested_datetime or not sr.service_code:
        return None
    service = (await db.execute(
        select(ServiceDefinition).where(ServiceDefinition.service_code == sr.service_code)
    )).scalar_one_or_none()
    hours = getattr(service, "sla_hours", None) if service else None
    if not hours or hours <= 0:
        return None
    requested = sr.requested_datetime
    if requested.tzinfo is None:
        requested = requested.replace(tzinfo=timezone.utc)
    return (requested + timedelta(hours=int(hours))).isoformat()


async def _dept_name(db, sr: ServiceRequest) -> Optional[str]:
    """Resolve the assigned department's name for the outbound payload without
    relying on a lazy relationship load (which errors under the async engine)."""
    if not sr.assigned_department_id:
        return None
    from app.models import Department
    dept = (await db.execute(
        select(Department).where(Department.id == sr.assigned_department_id)
    )).scalar_one_or_none()
    return dept.name if dept else None


async def _apply_work_order_fields(db, sr, record, integration) -> bool:
    """Reflect a work-order update from the vendor into Pinpoint as an internal
    timeline comment (and fill assignment if we don't have one locally), without
    clobbering staff-owned fields. Returns True if anything was recorded."""
    bits = []
    if record.work_order_id:
        bits.append(f"work order {record.work_order_id}")
    if record.assigned_department:
        bits.append(f"dept: {record.assigned_department}")
    if record.assigned_to:
        bits.append(f"assigned to: {record.assigned_to}")
    if record.scheduled_datetime:
        bits.append(f"scheduled: {record.scheduled_datetime.date().isoformat()}")
    if record.due_datetime:
        bits.append(f"due: {record.due_datetime.date().isoformat()}")
    if record.priority:
        bits.append(f"priority: {record.priority}")
    if record.resolution:
        bits.append(f"resolution: {record.resolution}")
    if not bits:
        return False

    # Fill local assignment only if empty — never overwrite a staff assignment.
    if record.assigned_to and not sr.assigned_to:
        sr.assigned_to = record.assigned_to[:100]

    from app.models import RequestComment
    summary = f"[{integration.display_name}] Work order update — " + "; ".join(bits)
    # De-dupe: skip if the most recent integration note is identical.
    last = (await db.execute(
        select(RequestComment).where(
            RequestComment.service_request_id == sr.id,
            RequestComment.username == integration.display_name,
        ).order_by(RequestComment.id.desc()).limit(1)
    )).scalar_one_or_none()
    if last and last.content == summary:
        return False
    db.add(RequestComment(
        service_request_id=sr.id,
        username=integration.display_name,
        content=summary,
        visibility="internal",
    ))
    return True


_MAX_MEDIA = 3
_MAX_MEDIA_BYTES = 15 * 1024 * 1024  # 15 MB per photo


async def _fetch_hosted_photo(url: str):
    """(bytes, mime) for one http(s) photo, or None.

    The address is resolved once, checked, and then connected to directly (the
    name still goes in Host and TLS SNI, so the certificate is checked against
    it). Checking a name and letting the client resolve it again leaves a
    window for the DNS answer to change to an internal address in between.
    The body is streamed and abandoned past _MAX_MEDIA_BYTES rather than read
    whole into memory first.
    """
    import asyncio
    import socket
    from urllib.parse import urlsplit
    import httpx
    from app.integrations.base import _is_disallowed_ip, HTTP_TIMEOUT

    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host:
        return None
    port = parts.port or (443 if parts.scheme == "https" else 80)
    infos = await asyncio.to_thread(socket.getaddrinfo, host, port, proto=socket.IPPROTO_TCP)
    addresses = sorted({info[4][0] for info in infos})
    if not addresses or any(_is_disallowed_ip(ip) for ip in addresses):
        return None
    ip = addresses[0]
    pinned = parts._replace(netloc=f"[{ip}]:{port}" if ":" in ip else f"{ip}:{port}").geturl()
    name = f"[{host}]" if ":" in host else host
    host_header = name if parts.port is None else f"{name}:{parts.port}"

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=False) as client:
        async with client.stream("GET", pinned, headers={"Host": host_header},
                                 extensions={"sni_hostname": host}) as resp:
            resp.raise_for_status()
            mime = (resp.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
            if not mime.startswith("image/"):
                return None
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > _MAX_MEDIA_BYTES:
                return None
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body += chunk
                if len(body) > _MAX_MEDIA_BYTES:
                    return None
    return (bytes(body), mime) if body else None


async def _decode_media(sr: ServiceRequest, max_items: int = _MAX_MEDIA):
    """Resolve a request's photos to (filename, bytes, content_type) tuples.

    Handles both embedded base64 data-URIs and http(s)-hosted images — the
    latter are downloaded (SSRF-guarded with the address pinned, size-capped
    while streaming) so an externally-hosted photo actually attaches to the
    work order instead of being skipped."""
    documents = []
    for i, url in enumerate((sr.media_urls or [])[:max_items]):
        if not isinstance(url, str):
            continue
        match = _DATA_URI_RE.match(url)
        if match:
            mime, b64 = match.groups()
            try:
                content = base64.b64decode(b64)
            except Exception:
                continue
            ext = _EXT_BY_MIME.get(mime, "bin")
            documents.append((f"{sr.service_request_id}-photo-{i + 1}.{ext}", content, mime))
            continue
        if url.startswith(("http://", "https://")):
            try:
                fetched = await _fetch_hosted_photo(url)
            except Exception as e:
                logger.debug(f"[Integrations] Could not fetch hosted photo for {sr.service_request_id}: {e}")
                continue
            if fetched:
                content, mime = fetched
                ext = _EXT_BY_MIME.get(mime, "bin")
                documents.append((f"{sr.service_request_id}-photo-{i + 1}.{ext}", content, mime))
    return documents


async def _push_documents(db, connector, integration, link, sr):
    """Upload any not-yet-pushed photos to the linked external record. Tracks a
    per-link count so photos added after the initial push sync on a later run
    (e.g. on the next status change)."""
    if "documents" not in connector.capabilities:
        return
    already = link.documents_pushed_count or 0
    documents = await _decode_media(sr)
    new_docs = documents[already:]
    if not new_docs:
        return
    pushed = 0
    try:
        for filename, content, mime in new_docs:
            await connector.push_document(link.external_id, filename, content, mime)
            pushed += 1
        link.documents_pushed_count = already + pushed
        await _log(db, integration.id, "push_documents", "success",
                   f"{sr.service_request_id}: {pushed} photo(s) attached", pushed)
    except Exception as e:
        # Persist however many succeeded so a retry doesn't re-upload them.
        link.documents_pushed_count = already + pushed
        await _log(db, integration.id, "push_documents", "error",
                   f"{sr.service_request_id}: {_safe_error(e)} ({pushed} uploaded before failure)")
        logger.warning(f"[Integrations] Document push to {integration.platform} failed: {e}")


async def _import_external_record(db, integration, record):
    """Create a local service request from a platform-originated record."""
    config = integration.config or {}
    # service_code_map_in: the vendor's code or name -> ours. The vendor's code
    # is tried first (it is what a mapping screen lists), then its name.
    raw = record.raw if isinstance(record.raw, dict) else {}
    local_code = local_code_for(config, raw.get("service_code"), record.service_name)
    local_code = local_code or config.get("default_local_service_code")

    service = None
    if local_code:
        service = (await db.execute(
            select(ServiceDefinition).where(
                ServiceDefinition.service_code == local_code,
                ServiceDefinition.is_active == True,  # noqa: E712
            )
        )).scalar_one_or_none()
    if not service:
        service = (await db.execute(
            select(ServiceDefinition).where(ServiceDefinition.is_active == True).limit(1)  # noqa: E712
        )).scalar_one_or_none()
    if not service:
        return None

    # Same location rule as every other intake path; see location_policy.
    from app.services import location_policy
    address, lat, lng = location_policy.apply(
        getattr(service, "location_mode", None), record.address, record.lat, record.long,
        enforce_required=False)

    from app.api.open311 import generate_request_id
    sr = ServiceRequest(
        service_request_id=generate_request_id(),
        service_code=service.service_code,
        service_name=service.service_name,
        description=record.description or f"Imported from {integration.display_name} (#{record.external_id})",
        address=address,
        lat=lat,
        long=lng,
        email=f"integration-{integration.platform}@intake.local",
        source=f"integration_{integration.platform}",
        status=record.status or "open",
        assigned_department_id=service.assigned_department_id,
        gis_context=await _gis_context(db, lat, lng, service.service_code),
    )
    db.add(sr)
    await db.flush()
    db.add(IntegrationLink(
        integration_id=integration.id,
        service_request_id=sr.id,
        external_id=record.external_id,
        external_status=clip_external_status(record.raw_status),
        direction="pulled",
        last_pulled_at=datetime.now(timezone.utc),
    ))
    db.add(RequestAuditLog(
        service_request_id=sr.id,
        action="submitted",
        new_value=sr.status,
        actor_type="integration",
        actor_name=integration.display_name,
    ))
    return sr


async def _gis_context(db, lat, lng, service_code):
    """The imported report's location context, as every intake path records it."""
    from app.services import gis_layers
    return await gis_layers.context_for_point(db, lat, lng, service_code)


# A pull can surface many old changes at once -- the first poll after a
# connection is set up, or after this code first polled every linked record.
# Changes the vendor made more than this long ago are applied quietly, and at
# most this many residents are emailed per pull; the rest are applied without
# a message rather than sending a burst of "your report was closed" emails
# about reports closed months ago.
NOTIFY_MAX_AGE = timedelta(hours=48)
NOTIFY_MAX_PER_RUN = 25


def _fresh_enough_to_notify(record) -> bool:
    when = getattr(record, "updated_at", None)
    if when is None:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - when <= NOTIFY_MAX_AGE


def notify_external_status_change(request_id: int, old_status: Optional[str],
                                  completion_message: Optional[str], actor: Optional[str]) -> None:
    """Tell the resident (and assigned staff) about a status the vendor set.

    The same two tasks a staff status change enqueues in api/open311.py. A
    pothole closed by the county crew in Accela is closed for the resident too,
    and they used to find out only by checking. Call only after the change is
    committed. Never raises: enqueue() swallows broker errors.
    """
    from app.tasks.service_requests import notify_staff_of_activity, send_branded_notification
    enqueue(send_branded_notification, request_id, "status_update",
            old_status=old_status, completion_message=completion_message)
    enqueue(notify_staff_of_activity, request_id, "status_changes", actor=actor)


async def _apply_inbound_status(db, sr, link, record, connector, integration):
    """Mirror a vendor status onto the local request when the vendor moved.

    Records the vendor's raw word on the link every time, and changes the local
    status only when `decide_inbound_status` says the vendor genuinely changed
    it since we last saw or sent it. Returns ``(request id, old status,
    completion message)`` for the notification, or None when nothing changed.
    """
    previous_raw = link.external_status
    current_raw = record.raw_status if record.raw_status is not None else record.status
    new_status = decide_inbound_status(
        previous_raw=previous_raw, current_raw=current_raw,
        inbound_status=record.status, local_status=sr.status,
        map_in=connector.map_status_in,
    )
    if current_raw is not None:
        link.external_status = clip_external_status(current_raw)
    if not new_status:
        return None
    old_status = sr.status
    now = datetime.now(timezone.utc)
    sr.status = new_status
    sr.updated_datetime = now
    if new_status == "closed":
        sr.closed_datetime = now
        if record.resolution and not sr.completion_message:
            sr.completion_message = record.resolution
        elif record.status_notes and not sr.completion_message:
            sr.completion_message = record.status_notes
        if not sr.closed_substatus:
            sr.closed_substatus = "resolved"
    db.add(RequestAuditLog(
        service_request_id=sr.id,
        action="status_change",
        old_value=old_status,
        new_value=new_status,
        actor_type="integration",
        actor_name=integration.display_name,
    ))
    return (sr.id, old_status, sr.completion_message, _fresh_enough_to_notify(record))


PENDING_ID_NOTE = ("Waiting for the vendor to assign a record number. "
                   "Status updates start once it does.")


async def _resolve_pending_links(db, connector, integration) -> int:
    """Swap ``token:`` placeholders for the vendor's real record ids.

    A GeoReport v2 server may answer a create with a token and assign the id
    later. Tried on every pull until the id arrives; a token that never resolves
    stays visible on the link as a sync error rather than silently polling a
    record id that does not exist.
    """
    links = (await db.execute(
        select(IntegrationLink).where(
            IntegrationLink.integration_id == integration.id,
            IntegrationLink.external_id.like(f"{PENDING_ID_PREFIX}%"),
        ).limit(200)
    )).scalars().all()
    resolved = 0
    for link in links:
        try:
            real = await connector.resolve_pending_id(link.external_id)
        except Exception as exc:  # one bad token must not stop the poll
            link.sync_error = f"Waiting for the vendor to assign a record number: {_safe_error(exc)}"[:1000]
            continue
        if real and not str(real).startswith(PENDING_ID_PREFIX):
            link.external_id = str(real)[:200]
            link.sync_error = None
            resolved += 1
        else:
            link.sync_error = PENDING_ID_NOTE
    if links:
        await db.flush()
    return resolved


# Linked records polled per run: every open one, plus anything closed in the
# last month (a vendor reopening a closed record is rare but real).
LINKED_POLL_LIMIT = 2000
LINKED_POLL_RECENT_CLOSED = timedelta(days=30)


async def _linked_external_ids(db, integration_id: int):
    from sqlalchemy import or_
    cutoff = datetime.now(timezone.utc) - LINKED_POLL_RECENT_CLOSED
    rows = (await db.execute(
        select(IntegrationLink.external_id)
        .join(ServiceRequest, IntegrationLink.service_request_id == ServiceRequest.id)
        .where(
            IntegrationLink.integration_id == integration_id,
            ~IntegrationLink.external_id.like(f"{PENDING_ID_PREFIX}%"),
            ServiceRequest.deleted_at.is_(None),
            or_(ServiceRequest.status != "closed", ServiceRequest.closed_datetime >= cutoff,
                ServiceRequest.closed_datetime.is_(None)),
        )
        .order_by(IntegrationLink.id.desc())
        .limit(LINKED_POLL_LIMIT)
    )).scalars().all()
    return [r for r in rows if r]


async def _collect_pull_records(db, connector, integration):
    """What a poll brings back from this vendor.

    Most vendors expose a change feed (`pull_updates(since)`). A vendor with
    capability "pull_linked" (Open311) does not: its only date filter is on when
    a request was filed, so status changes are read by asking for the records we
    are linked to by id, and the date window is used only to discover new
    records when the town has asked to import them.
    """
    if "pull_linked" not in connector.capabilities:
        return await connector.pull_updates(since=_pull_since(integration))
    await _resolve_pending_links(db, connector, integration)
    records = list(await connector.pull_linked(await _linked_external_ids(db, integration.id)))
    if _flag(integration.config, "import_new_records"):
        seen = {r.external_id for r in records}
        for record in await connector.pull_updates(since=_pull_since(integration)):
            if record.external_id not in seen:
                records.append(record)
    return records


async def _log_connector_warnings(db, integration_id: int, operation: str, connector, context: str = "") -> None:
    """Write what a connector left off or changed to the sync log as warnings,
    where the Activity drawer and the Failed syncs panel show them."""
    take = getattr(connector, "take_warnings", None)
    for message in (take() if callable(take) else []):
        await _log(db, integration_id, operation, "warning",
                   f"{context}: {message}" if context else message)


async def _log(db, integration_id: int, operation: str, status: str, detail: str = "", count: int = 0):
    db.add(IntegrationSyncLog(
        integration_id=integration_id,
        operation=operation,
        status=status,
        detail=detail[:2000] if detail else None,
        request_count=count,
    ))
    await db.commit()


# Deliberately not a retrying task.
#
# These used to be declared `bind=True, max_retries=3, default_retry_delay=60`
# and never once called `self.retry`, so the policy was decoration: an admin
# reading it would believe a failed push is tried again three times, and none
# of them ever was. Rather than start calling `self.retry` -- which would
# re-enter the whole loop and re-push to the integrations that had already
# succeeded -- the declaration is removed, because retrying is already handled
# at the two layers that can do it safely:
#
#   * RetryTransport (app/integrations/base.py) retries the individual HTTP
#     call, and only where a retry cannot duplicate a record;
#   * the circuit breaker stops hammering a vendor that is genuinely down, and
#     each loop records its own failure per integration and carries on.
@asynccontextmanager
async def _request_push_lock(request_id: int):
    """Serialise create-pushes of one report across workers.

    A report is pushed from two places now -- triage finishing, and the delayed
    safety-net push queued at intake -- and the "already linked?" check alone
    cannot stop two runs that start together from both filing it. A Postgres
    session advisory lock keyed on the report makes the second run wait, then
    find the link and skip. Held on its own session so the push's commits do not
    release it; anything but Postgres (the test suite's SQLite) runs unlocked.
    """
    async with SessionLocal() as lock_session:
        conn = await lock_session.connection()
        locked = conn.dialect.name == "postgresql"
        if locked:
            await conn.execute(text("SELECT pg_advisory_lock(hashtext('pinpoint-integration-push'), :rid)"),
                               {"rid": int(request_id)})
        try:
            yield
        finally:
            if locked:
                await conn.execute(text("SELECT pg_advisory_unlock(hashtext('pinpoint-integration-push'), :rid)"),
                                   {"rid": int(request_id)})


@celery_app.task
def push_request_to_integrations(request_id: int):
    """Push a newly created request to all enabled push integrations."""
    run_async(_push_new_request(request_id))


async def _push_new_request(request_id: int) -> set:
    """Create the report on every push integration it is not linked to yet.
    Returns the ids of the integrations it was newly linked to."""
    from app.integrations import build_connector_for

    created: set = set()
    async with _request_push_lock(request_id):
        async with SessionLocal() as db:
            sr = (await db.execute(
                select(ServiceRequest).where(ServiceRequest.id == request_id)
            )).scalar_one_or_none()
            if not sr:
                return

            integrations = (await db.execute(
                select(IntegrationConfig).where(
                    IntegrationConfig.enabled == True,  # noqa: E712
                    IntegrationConfig.sync_direction.in_(["push", "bidirectional"]),
                )
            )).scalars().all()

            for integration in integrations:
                if _retired(integration):
                    continue
                # Skip if already linked (retries / duplicate dispatch)
                existing = (await db.execute(
                    select(IntegrationLink).where(
                        IntegrationLink.integration_id == integration.id,
                        IntegrationLink.service_request_id == sr.id,
                    )
                )).scalar_one_or_none()
                if existing:
                    # Already pushed (a queued retry, or a push whose enqueue
                    # "failed" but was delivered): clear any backlog row so it
                    # isn't replayed every beat and left in Failed syncs.
                    await _clear_dead_letter(db, integration.id, "push", service_request_id=sr.id)
                    continue
                # Never echo a request back to the platform it came from
                if sr.source == f"integration_{integration.platform}":
                    continue

                try:
                    connector = await build_connector_for(integration)
                    if "push" not in connector.capabilities:
                        continue
                    # Behind the breaker. Without it a vendor that is properly
                    # down makes every queued report pay the full retry budget --
                    # three attempts and up to eight seconds of backoff each --
                    # before failing anyway, and the worker pool fills behind a
                    # service that is not coming back this minute. This also
                    # records the outcome, so the admin badge reflects real
                    # pushes rather than only whenever someone pressed Test.
                    payload = _build_payload(
                        sr, integration.config or {},
                        await _dept_name(db, sr), await _due_date(db, sr),
                    )
                    record = await guard(
                        health_key(integration.platform),
                        lambda: connector.push_request(payload),
                        db=db,
                        provider=integration.platform,
                    )
                    pending = str(record.external_id).startswith(PENDING_ID_PREFIX)
                    link = IntegrationLink(
                        integration_id=integration.id,
                        service_request_id=sr.id,
                        external_id=record.external_id,
                        external_status=clip_external_status(record.raw_status),
                        direction="pushed",
                        last_pushed_at=datetime.now(timezone.utc),
                    )
                    if pending:
                        link.sync_error = PENDING_ID_NOTE
                    db.add(link)
                    # Committed here, before anything else in this iteration can
                    # fail. The vendor's record exists as of the line above; if
                    # this transaction rolls back the link does not exist, the
                    # "already linked?" check at the top of the loop finds
                    # nothing on the next attempt, and the same pothole is filed
                    # at the county twice. Everything after this point -- the
                    # sync-log row, the photo upload -- is allowed to fail
                    # without costing us the link.
                    await db.commit()
                    await _log(db, integration.id, "push", "success",
                               f"{sr.service_request_id} -> {record.external_id}", 1)
                    await _log_connector_warnings(db, integration.id, "push", connector,
                                                  sr.service_request_id)
                    await _clear_dead_letter(db, integration.id, "push",
                                             service_request_id=sr.id)
                    logger.info(f"[Integrations] Pushed {sr.service_request_id} to {integration.platform} as {record.external_id}")
                    created.add(integration.id)
                    # Attach embedded photos to the newly created external record
                    await _push_documents(db, connector, integration, link, sr)
                    await db.commit()
                    # Triage may have finished while this push was in flight; if
                    # the priority moved since the payload was built, follow up.
                    await db.refresh(sr)
                    if (effective_priority(sr) != payload.get("priority")
                            and "push_priority" in connector.capabilities):
                        await _send_priority(db, connector, integration, link, sr)
                except Exception as e:
                    # Without this a DB-level failure leaves the session in
                    # PendingRollbackError, so `_log`'s own commit raises too and
                    # the remaining integrations in this loop are never tried --
                    # one vendor's problem silently becoming every vendor's.
                    await db.rollback()
                    await _log(db, integration.id, "push", "error",
                               f"{sr.service_request_id}: {_safe_error(e)}")
                    # The report still has to reach them. Logging it and moving
                    # on is how a twenty-minute outage silently costs the town
                    # every report filed during it.
                    await _record_dead_letter(db, integration.id, "push", e,
                                              service_request_id=sr.id)
                    logger.warning(f"[Integrations] Push to {integration.platform} failed: {e}")

    return created


@celery_app.task  # not retrying -- see push_request_to_integrations
def push_status_to_integrations(request_id: int, notes: str = None):
    """Propagate a local status change to all platforms the request is linked to."""
    from app.integrations import build_connector_for

    async def _push_status():
        async with SessionLocal() as db:
            sr = (await db.execute(
                select(ServiceRequest).where(ServiceRequest.id == request_id)
            )).scalar_one_or_none()
            if not sr:
                return

            links = (await db.execute(
                select(IntegrationLink, IntegrationConfig)
                .join(IntegrationConfig, IntegrationLink.integration_id == IntegrationConfig.id)
                .where(
                    IntegrationLink.service_request_id == sr.id,
                    IntegrationConfig.enabled == True,  # noqa: E712
                )
            )).all()

            for link, integration in links:
                if _retired(integration):
                    continue
                # Read while the session is certainly usable. After a rollback
                # the instance is expired, and building an UPDATE from it would
                # need to re-read the primary key -- a lazy load, which under the
                # async engine raises rather than quietly querying.
                link_id = link.id
                try:
                    connector = await build_connector_for(integration)
                    if "push_status" not in connector.capabilities:
                        continue
                    await guard(
                        health_key(integration.platform),
                        lambda: connector.push_status(link.external_id, sr.status, notes),
                        db=db,
                        provider=integration.platform,
                    )
                    # What we sent becomes the baseline the next pull compares
                    # against, so our own change is never read back as theirs.
                    link.external_status = clip_external_status(connector.map_status_out(sr.status))
                    link.last_pushed_at = datetime.now(timezone.utc)
                    link.sync_error = None
                    await _log(db, integration.id, "push_status", "success",
                               f"{sr.service_request_id} -> {sr.status}", 1)
                    await _log_connector_warnings(db, integration.id, "push_status", connector,
                                                  sr.service_request_id)
                    await _clear_dead_letter(db, integration.id, "push_status",
                                             service_request_id=sr.id)
                    # Attach any photos added since the last push (idempotent).
                    await _push_documents(db, connector, integration, link, sr)
                except Exception as e:
                    # Same reason as the create path: a poisoned session makes
                    # `_log` raise on its commit and abandons every integration
                    # after this one.
                    await db.rollback()
                    # By id rather than through the expired instance, and issued
                    # after the rollback so it is not discarded by it.
                    await db.execute(
                        update(IntegrationLink)
                        .where(IntegrationLink.id == link_id)
                        .values(sync_error=_safe_error(e)[:1000])
                    )
                    await _log(db, integration.id, "push_status", "error",
                               f"{sr.service_request_id}: {_safe_error(e)}")
                    # A status the vendor never received leaves their record
                    # showing an open job the town closed weeks ago.
                    await _record_dead_letter(db, integration.id, "push_status", e,
                                              service_request_id=sr.id,
                                              payload={"notes": notes} if notes else {})
                    logger.warning(f"[Integrations] Status push to {integration.platform} failed: {e}")
            await db.commit()

    run_async(_push_status())


async def _send_priority(db, connector, integration, link, sr) -> bool:
    """Send the report's current priority to one linked platform. Never raises:
    a failure is logged and kept in Failed syncs to be retried, the same as a
    status the vendor never received."""
    # Read out first: after a rollback these instances are expired, and reading
    # them then would need a lazy load the async engine refuses.
    integration_id, platform = integration.id, integration.platform
    sr_id, sr_code = sr.id, sr.service_request_id
    external_id = link.external_id
    score = effective_priority(sr)
    if str(external_id).startswith(PENDING_ID_PREFIX):
        # No real record id to address yet. Only Open311-style platforms issue
        # placeholders, and those cannot take a priority change anyway.
        return False
    try:
        await guard(
            health_key(platform),
            lambda: connector.push_priority(external_id, score),
            db=db,
            provider=platform,
        )
        await _log(db, integration_id, "push_priority", "success",
                   f"{sr_code} -> priority {score:g}", 1)
        await _log_connector_warnings(db, integration_id, "push_priority", connector, sr_code)
        await _clear_dead_letter(db, integration_id, "push_priority", service_request_id=sr_id)
        return True
    except Exception as e:
        await db.rollback()
        await _log(db, integration_id, "push_priority", "error", f"{sr_code}: {_safe_error(e)}")
        # A work order the crew sorts by priority, still showing the score from
        # before staff changed it, is the disagreement this exists to prevent.
        await _record_dead_letter(db, integration_id, "push_priority", e, service_request_id=sr_id)
        logger.warning(f"[Integrations] Priority push to {platform} failed: {e}")
        return False


async def _push_priority(request_id: int, only_integrations: Optional[set] = None) -> int:
    """Update the priority on every linked platform that can take it.
    Returns how many updates landed."""
    from app.integrations import build_connector_for

    sent = 0
    async with SessionLocal() as db:
        sr = (await db.execute(
            select(ServiceRequest).where(ServiceRequest.id == request_id)
        )).scalar_one_or_none()
        if not sr:
            return 0
        links = (await db.execute(
            select(IntegrationLink, IntegrationConfig)
            .join(IntegrationConfig, IntegrationLink.integration_id == IntegrationConfig.id)
            .where(
                IntegrationLink.service_request_id == sr.id,
                IntegrationConfig.enabled == True,  # noqa: E712
            )
        )).all()
        for link, integration in links:
            if _retired(integration):
                continue
            if only_integrations is not None and integration.id not in only_integrations:
                continue
            try:
                connector = await build_connector_for(integration)
            except Exception as e:
                await _log(db, integration.id, "push_priority", "error",
                           f"{sr.service_request_id}: {_safe_error(e)}")
                continue
            if "push_priority" not in connector.capabilities:
                # Nothing to send here. Clear a backlog row recorded while the
                # worker was unreachable (it cannot tell which connections take
                # priority), or it would wait in Failed syncs forever.
                await _clear_dead_letter(db, integration.id, "push_priority", service_request_id=sr.id)
                continue
            if await _send_priority(db, connector, integration, link, sr):
                sent += 1
            # _send_priority may have rolled back; reload for the next link.
            await db.refresh(sr)
    return sent


@celery_app.task  # not retrying -- failures go to Failed syncs, like push_status
def push_priority_to_integrations(request_id: int):
    """Propagate a priority change (staff accepted the AI's score, or set
    their own) to every linked platform whose connection supports it."""
    return run_async(_push_priority(request_id))


@celery_app.task
def sync_after_triage(request_id: int):
    """AI triage has finished: get the triaged priority to the town's systems.

    Reports not yet sent anywhere are sent now, carrying the triaged priority.
    The intake path also queues a delayed push as a safety net for a slow or
    failing AI provider; the per-report lock and the already-linked check make
    whichever runs second a no-op. Platforms that got the report before triage
    finished get a priority update instead -- but only when the AI's score is
    what the report's priority now is (no staff override, which would already
    have been sent when staff set it).
    """
    async def _sync():
        async with SessionLocal() as db:
            already = set((await db.execute(
                select(IntegrationLink.integration_id)
                .where(IntegrationLink.service_request_id == request_id)
            )).scalars().all())
            sr = (await db.execute(
                select(ServiceRequest).where(ServiceRequest.id == request_id)
            )).scalar_one_or_none()
            if not sr:
                return {"created": 0, "updated": 0}
            if (sr.source or "").startswith("integration_"):
                # Imported from a vendor: it was never pushed onward before,
                # and the vendor's own priority is not ours to overwrite with
                # an AI suggestion. Explicit staff changes still sync.
                return {"created": 0, "updated": 0}
            ai = sr.ai_analysis if isinstance(sr.ai_analysis, dict) else {}
            triaged = (sr.manual_priority_score is None
                       and isinstance(ai.get("priority_score"), (int, float)))
        created = await _push_new_request(request_id)
        updated = await _push_priority(request_id, only_integrations=already) if (triaged and already) else 0
        return {"created": len(created), "updated": updated}

    return run_async(_sync())


@celery_app.task
def pull_integration_updates(integration_id: Optional[int] = None):
    """Poll pull-enabled platforms and mirror external status changes.

    Runs on the beat over every enabled integration, or over one of them when an
    admin presses "Check for updates" on a card. Scoping matters beyond
    tidiness: the unscoped version meant pressing the button on a newly
    configured connector also polled every other vendor the town uses, so a
    broken one wrote an error row to its sync log at a moment nobody had asked
    it to do anything -- and the admin watching a different card had no way to
    connect the two.
    """
    from app.integrations import build_connector_for

    async def _pull():
        async with SessionLocal() as db:
            query = select(IntegrationConfig).where(
                IntegrationConfig.enabled == True,  # noqa: E712
                IntegrationConfig.sync_direction.in_(["pull", "bidirectional"]),
            )
            if integration_id is not None:
                query = query.where(IntegrationConfig.id == integration_id)
            integrations = (await db.execute(query)).scalars().all()

            for integration in integrations:
                if _retired(integration):
                    continue
                # Read while the session is certainly usable; see the error
                # handler below for why they cannot be read from the instance
                # after a rollback.
                # `row_id`, not `integration_id`. Reassigning the task's
                # parameter name here makes it local to this whole closure, so
                # the `if integration_id is not None` filter above raised
                # UnboundLocalError before the first query -- every beat tick
                # and every manual "Check for updates" died at the top.
                row_id, platform = integration.id, integration.platform
                try:
                    connector = await build_connector_for(integration)
                    if "pull" not in connector.capabilities:
                        continue
                    # Stamped before the fetch, not after it. `last_sync_at` used
                    # to be set to now() once the records were in hand, so
                    # anything the vendor changed *while* we were fetching --
                    # a poll spanning several pages of a slow API can take
                    # tens of seconds -- fell into a window that the next run
                    # started after. Those updates were skipped forever, and
                    # nothing anywhere would ever have said so.
                    started_at = datetime.now(timezone.utc)
                    # Behind the same breaker, and recorded to the same health
                    # row, as a resident-report push. The poll used to call the
                    # connector directly, so a vendor that had stopped answering
                    # failed here every fifteen minutes and the only trace was
                    # `last_sync_error` -- which nothing reads. Health said
                    # "working" on the strength of whatever push last succeeded,
                    # the daily sweep was the first thing to notice, and until it
                    # ran the badge was green while nothing came back.
                    records = await guard(
                        health_key(platform),
                        lambda: _collect_pull_records(db, connector, integration),
                        db=db,
                        provider=platform,
                    )
                    updated = 0
                    imported = 0
                    notifications = []
                    for record in records:
                        link = (await db.execute(
                            select(IntegrationLink).where(
                                IntegrationLink.integration_id == integration.id,
                                IntegrationLink.external_id == record.external_id,
                            )
                        )).scalar_one_or_none()
                        if not link:
                            # Platform-originated record we've never seen — import it
                            # as a new local request when enabled
                            if _flag(integration.config, "import_new_records"):
                                new_sr = await _import_external_record(db, integration, record)
                                if new_sr:
                                    imported += 1
                            continue
                        link.last_pulled_at = datetime.now(timezone.utc)
                        sr = (await db.execute(
                            select(ServiceRequest).where(ServiceRequest.id == link.service_request_id)
                        )).scalar_one_or_none()
                        if not sr:
                            continue

                        # Reflect work-order fields (assignment/schedule/
                        # resolution) as an internal timeline note — these often
                        # change without a status change, so do it first.
                        if await _apply_work_order_fields(db, sr, record, integration):
                            updated += 1

                        # Status: applied only when the vendor actually moved.
                        # Comparing the mapped status with ours on every poll
                        # undid staff work wherever the vendor's vocabulary is
                        # coarser than ours (Open311 has no "in progress").
                        change = await _apply_inbound_status(db, sr, link, record, connector, integration)
                        if change:
                            notifications.append(change)
                            updated += 1

                    integration.last_sync_at = started_at
                    integration.last_sync_status = "success"
                    integration.last_sync_error = None
                    newest = _newest_change(records)
                    await _log(db, integration.id, "pull", "success",
                               f"{len(records)} record(s) fetched, {updated} status change(s) applied, "
                               f"{imported} new request(s) imported"
                               + (f", newest change {newest.isoformat()}" if newest else ""),
                               len(records))
                    # After the commit in _log, so a resident is never told about
                    # a change that then rolled back.
                    sent = 0
                    for request_pk, old_status, message, fresh in notifications:
                        if not fresh or sent >= NOTIFY_MAX_PER_RUN:
                            continue
                        notify_external_status_change(request_pk, old_status, message,
                                                      integration.display_name)
                        sent += 1
                    if len(notifications) > sent:
                        logger.info("[Integrations] %s: %d status change(s) applied without a resident "
                                    "message (older than %s or over the per-pull cap)",
                                    integration.platform, len(notifications) - sent, NOTIFY_MAX_AGE)
                except CircuitOpen as e:
                    # Already known to be down; `guard` declined the call rather
                    # than making it. Not recorded as a new failure -- the
                    # failures that opened the circuit are in the row already,
                    # and counting a call we chose not to make would inflate the
                    # number that decides blip from outage.
                    await db.rollback()
                    await _log(db, row_id, "pull", "skipped", _safe_error(e))
                    continue
                except Exception as e:
                    # Clear any pending-rollback state before writing the error
                    # log, so one bad record can't poison the whole beat cycle.
                    await db.rollback()
                    # `last_sync_at` is deliberately left where it was. It is the
                    # watermark the next poll reads from, and moving it after a
                    # failed fetch would step over the very window that failed --
                    # so a vendor outage of one beat interval would permanently
                    # lose every change made during it. The status and error
                    # below are what tell the admin the last attempt failed.
                    #
                    # Written by id: after the rollback the instance is expired,
                    # and assembling an UPDATE from it needs a lazy re-read of
                    # the primary key, which raises under the async engine.
                    await db.execute(
                        update(IntegrationConfig)
                        .where(IntegrationConfig.id == row_id)
                        .values(last_sync_status="error", last_sync_error=_safe_error(e)[:1000])
                    )
                    await _log(db, row_id, "pull", "error", _safe_error(e))
                    logger.warning(f"[Integrations] Pull from {platform} failed: {e}")
            await db.commit()

    run_async(_pull())


@celery_app.task  # not retrying -- see push_request_to_integrations
def refresh_request_from_integrations(request_id: int):
    """On-demand: pull the latest work-order state for ONE request from each
    platform it's linked to (uses the connector's fetch_record). Lets staff hit
    "Refresh work order" and see current assignment/schedule/status without
    waiting for the scheduled pull. Returns a small summary dict."""
    from app.integrations import build_connector_for

    async def _refresh():
        applied = 0
        notifications = []
        async with SessionLocal() as db:
            sr = (await db.execute(
                select(ServiceRequest).where(ServiceRequest.id == request_id)
            )).scalar_one_or_none()
            if not sr:
                return {"ok": False, "detail": "Request not found"}

            links = (await db.execute(
                select(IntegrationLink).where(IntegrationLink.service_request_id == sr.id)
            )).scalars().all()
            for link in links:
                integration = (await db.execute(
                    select(IntegrationConfig).where(
                        IntegrationConfig.id == link.integration_id,
                        IntegrationConfig.enabled == True,  # noqa: E712
                    )
                )).scalar_one_or_none()
                if not integration or _retired(integration):
                    continue
                try:
                    connector = await build_connector_for(integration)
                    if str(link.external_id).startswith(PENDING_ID_PREFIX):
                        real = await connector.resolve_pending_id(link.external_id)
                        if not real or str(real).startswith(PENDING_ID_PREFIX):
                            continue
                        link.external_id = str(real)[:200]
                        link.sync_error = None
                    record = await connector.fetch_record(link.external_id)
                    if not record:
                        continue
                    link.last_pulled_at = datetime.now(timezone.utc)
                    if await _apply_work_order_fields(db, sr, record, integration):
                        applied += 1
                    change = await _apply_inbound_status(db, sr, link, record, connector, integration)
                    if change:
                        notifications.append((*change, integration.display_name))
                        applied += 1
                except Exception as e:
                    logger.warning(f"[Integrations] Refresh from {integration.platform} failed: {e}")
            await db.commit()
        for request_pk, old_status, message, fresh, actor in notifications[:NOTIFY_MAX_PER_RUN]:
            if fresh:
                notify_external_status_change(request_pk, old_status, message, actor)
        return {"ok": True, "applied": applied}

    return run_async(_refresh())


@celery_app.task  # not retrying -- see push_request_to_integrations
def push_comment_to_integrations(comment_id: int):
    """Post an external-visibility comment to every platform its request is linked to."""
    from app.integrations import build_connector_for

    async def _push_comment():
        async with SessionLocal() as db:
            comment = (await db.execute(
                select(RequestComment).where(RequestComment.id == comment_id)
            )).scalar_one_or_none()
            if not comment or comment.visibility != "external" or comment.external_ref:
                return  # only outbound-eligible comments; never echo imported ones

            links = (await db.execute(
                select(IntegrationLink, IntegrationConfig)
                .join(IntegrationConfig, IntegrationLink.integration_id == IntegrationConfig.id)
                .where(
                    IntegrationLink.service_request_id == comment.service_request_id,
                    IntegrationConfig.enabled == True,  # noqa: E712
                )
            )).all()

            for link, integration in links:
                if _retired(integration):
                    continue
                # Already posted to *this* platform. The echo-dedup markers are
                # written on success, so their presence means the vendor has it
                # -- and this task can legitimately run twice for one comment: a
                # Celery redelivery, or a dead-letter replay for a second
                # integration that failed while this one succeeded. Without the
                # check the replay posts the same sentence to the vendor again.
                if _comment_fp(comment.content) in set(link.pushed_comment_ids or []):
                    continue
                try:
                    connector = await build_connector_for(integration)
                    if "comments" not in connector.capabilities:
                        continue
                    external_comment_id = await connector.push_comment(
                        link.external_id, comment.username, comment.content
                    )
                    # Track what we sent so pulls don't re-import our own
                    # comments. Store the external id when the platform returns
                    # one, plus a content fingerprint as a fallback for
                    # platforms that return no id on create (else our own
                    # comment echoes back as a duplicate on the next pull).
                    markers = [_comment_fp(comment.content)]
                    if external_comment_id:
                        markers.append(external_comment_id)
                    link.pushed_comment_ids = [*(link.pushed_comment_ids or []), *markers]
                    await _log(db, integration.id, "push_comment", "success",
                               f"comment {comment.id} -> {link.external_id}", 1)
                    await _clear_dead_letter(db, integration.id, "push_comment",
                                             comment_id=comment.id)
                except Exception as e:
                    await db.rollback()
                    await _log(db, integration.id, "push_comment", "error",
                               f"comment {comment.id}: {_safe_error(e)}")
                    await _record_dead_letter(db, integration.id, "push_comment", e,
                                              service_request_id=comment.service_request_id,
                                              comment_id=comment.id)
                    logger.warning(f"[Integrations] Comment push to {integration.platform} failed: {e}")
            await db.commit()

    run_async(_push_comment())


@celery_app.task
def pull_integration_comments(integration_id: Optional[int] = None):
    """Import new external comments on linked, active requests.

    Scoped to one integration when an admin asked for one; see
    pull_integration_updates for why that matters.
    """
    from app.integrations import build_connector_for

    async def _pull_comments():
        async with SessionLocal() as db:
            query = select(IntegrationConfig).where(
                IntegrationConfig.enabled == True,  # noqa: E712
                IntegrationConfig.sync_direction.in_(["pull", "bidirectional"]),
            )
            if integration_id is not None:
                query = query.where(IntegrationConfig.id == integration_id)
            integrations = (await db.execute(query)).scalars().all()

            for integration in integrations:
                if _retired(integration):
                    continue
                # Read while the session is certainly usable. The rollback in
                # the error handler expires the instance, and attribute access
                # on an expired instance raises under the async engine.
                # Same scoping trap as the pull loop above: the name must not
                # shadow the task parameter read a few lines up.
                row_id, platform = integration.id, integration.platform
                try:
                    connector = await build_connector_for(integration)
                    if "comments" not in connector.capabilities:
                        continue

                    # Only poll comments for requests still in flight (bounded per run)
                    links = (await db.execute(
                        select(IntegrationLink)
                        .join(ServiceRequest, IntegrationLink.service_request_id == ServiceRequest.id)
                        .where(
                            IntegrationLink.integration_id == integration.id,
                            ServiceRequest.status.in_(["open", "in_progress"]),
                            ServiceRequest.deleted_at.is_(None),
                        )
                        .limit(100)
                    )).scalars().all()

                    imported = 0
                    for link in links:
                        external_comments = await connector.pull_comments(link.external_id)
                        pushed_ids = set(link.pushed_comment_ids or [])
                        for ec in external_comments:
                            # Skip our own outbound comments echoing back —
                            # match on external id or on content fingerprint
                            # (covers platforms that returned no id on create).
                            if ec.external_id in pushed_ids or _comment_fp(ec.content) in pushed_ids:
                                continue
                            ref = f"{integration.id}:{ec.external_id}"
                            exists = (await db.execute(
                                select(RequestComment.id).where(RequestComment.external_ref == ref)
                            )).scalar_one_or_none()
                            if exists:
                                continue
                            db.add(RequestComment(
                                service_request_id=link.service_request_id,
                                username=(ec.author or integration.display_name)[:100],
                                content=ec.content[:5000],
                                visibility="external",
                                external_ref=ref,
                            ))
                            imported += 1
                        link.last_pulled_at = datetime.now(timezone.utc)

                    if imported or links:
                        await _log(db, integration.id, "pull_comments", "success",
                                   f"{len(links)} request(s) polled, {imported} comment(s) imported",
                                   imported)
                except Exception as e:
                    await db.rollback()
                    # Recorded, like every other real call to this vendor. A
                    # connector whose comment poll fails every fifteen minutes is
                    # a connector that is not working, and this path used to
                    # write a sync-log line no health surface reads.
                    await connector_health.record_failure(
                        db, health_key(platform), e, provider=platform)
                    await _log(db, row_id, "pull_comments", "error", _safe_error(e))
                    logger.warning(f"[Integrations] Comment pull from {platform} failed: {e}")
            await db.commit()

    run_async(_pull_comments())


@celery_app.task
def retry_integration_dead_letters(limit: int = 50):
    """Push again whatever is owed and due. Runs on the beat.

    Replay re-invokes the ordinary push task rather than reimplementing it. That
    is the whole reason this is small: `push_request_to_integrations` already
    skips an integration the report is linked to, `push_status_to_integrations`
    setting the same status twice is a no-op, and the comment path now checks
    the echo-dedup marker before posting -- so re-running the real task is
    idempotent per integration, and there is no second copy of the push logic to
    drift from the first.

    Success is recorded by the push path itself, which clears the backlog entry
    when it lands. Nothing here marks a row resolved: this task's only job is to
    ask again.

    Rows past `MAX_DEAD_LETTER_ATTEMPTS` have `next_attempt_at = None` and are
    not selected. They are not gone -- they are waiting for a person, which is
    what the admin endpoint is for.
    """
    async def _due():
        async with SessionLocal() as db:
            try:
                rows = (await db.execute(
                    select(IntegrationDeadLetter)
                    .join(IntegrationConfig,
                          IntegrationDeadLetter.integration_id == IntegrationConfig.id)
                    .where(
                        IntegrationDeadLetter.resolved_at.is_(None),
                        IntegrationDeadLetter.next_attempt_at.isnot(None),
                        IntegrationDeadLetter.next_attempt_at <= datetime.now(timezone.utc),
                        IntegrationConfig.enabled == True,  # noqa: E712
                    )
                    .order_by(IntegrationDeadLetter.next_attempt_at.asc())
                    .limit(max(1, min(int(limit or 50), 500)))
                )).scalars().all()
            except Exception as e:
                # No table yet (migration pending), or the query failed. Either
                # way the beat must not crash on it.
                logger.warning("[Integrations] could not read the push backlog: %s",
                               connector_health.clean_error(e))
                return []
            # Read out before the session closes: replaying opens its own.
            return [(r.operation, r.service_request_id, r.comment_id) for r in rows]

    work = run_async(_due())
    replayed = 0
    for operation, service_request_id, comment_id in work:
        try:
            if operation == "push" and service_request_id:
                push_request_to_integrations(service_request_id)
            elif operation == "push_status" and service_request_id:
                push_status_to_integrations(service_request_id)
            elif operation == "push_priority" and service_request_id:
                push_priority_to_integrations(service_request_id)
            elif operation == "push_comment" and comment_id:
                push_comment_to_integrations(comment_id)
            else:
                continue
            replayed += 1
        except Exception as e:
            # The push task records its own failure and reschedules the row.
            # Reaching here means the task itself blew up, which must not stop
            # the rest of the backlog.
            logger.warning("[Integrations] replay of %s failed: %s",
                           operation, connector_health.clean_error(e))
    return {"replayed": replayed, "due": len(work)}


@celery_app.task
def sync_integration_assets(integration_id: Optional[int] = None):
    """Mirror external asset inventories into Pinpoint map layers.

    Synced assets become a point layer usable for asset-linked request intake
    (residents pick the exact hydrant/streetlight/sign the report is about).

    On the nightly beat this covers every integration with config.sync_assets
    set. Called with an `integration_id` it runs that one regardless of the flag:
    an admin pressing "Sync assets now" is asking for this run and only this run.
    The endpoint used to grant the request by *setting* the flag, which enrolled
    the integration in the nightly job permanently, with no UI indication and no
    way back.
    """
    from app.integrations import build_connector_for

    async def _sync_assets():
        async with SessionLocal() as db:
            query = select(IntegrationConfig).where(
                IntegrationConfig.enabled == True  # noqa: E712
            )
            if integration_id is not None:
                query = query.where(IntegrationConfig.id == integration_id)
            integrations = (await db.execute(query)).scalars().all()

            for integration in integrations:
                if _retired(integration):
                    continue
                config = integration.config or {}
                # Read while the session is certainly usable. The rollback in
                # the error handler expires the instance, and attribute access
                # on an expired instance raises under the async engine. Not
                # named `integration_id`: the loop still consults that argument
                # to tell a one-off run from the nightly pass.
                row_id, platform = integration.id, integration.platform
                # The flag governs the unattended nightly pass only. A one-off
                # asked for by name does not need permission to be asked for.
                if integration_id is None and not _flag(config, "sync_assets"):
                    continue
                try:
                    connector = await build_connector_for(integration)
                    if "assets" not in connector.capabilities:
                        continue
                    features = await connector.pull_assets()
                    if not features:
                        await _log(db, integration.id, "sync_assets", "success",
                                   "0 mappable assets returned")
                        continue

                    geojson = {"type": "FeatureCollection", "features": features}
                    layer_id = config.get("asset_layer_id")
                    layer = None
                    if layer_id:
                        layer = (await db.execute(
                            select(MapLayer).where(MapLayer.id == layer_id)
                        )).scalar_one_or_none()
                    if layer:
                        layer.geojson = geojson
                        layer.updated_at = datetime.now(timezone.utc)
                    else:
                        layer = MapLayer(
                            name=f"{integration.display_name} Assets"[:100],
                            description=f"Asset inventory synced from {integration.display_name}",
                            layer_type="point",
                            geojson=geojson,
                            is_active=True,
                            show_on_resident_portal=_flag(config, "assets_on_resident_portal", default=True),
                            service_codes=config.get("asset_service_codes") or [],
                        )
                        db.add(layer)
                        await db.flush()
                        integration.config = {**config, "asset_layer_id": layer.id}
                    await _log(db, integration.id, "sync_assets", "success",
                               f"{len(features)} asset(s) synced to layer '{layer.name}'",
                               len(features))
                except Exception as e:
                    await db.rollback()
                    await connector_health.record_failure(
                        db, health_key(platform), e, provider=platform)
                    await _log(db, row_id, "sync_assets", "error", _safe_error(e))
                    logger.warning(f"[Integrations] Asset sync from {platform} failed: {e}")
            await db.commit()

    run_async(_sync_assets())
