"""
Audit Log API endpoints for Admin Console.
Provides querying, filtering, and export capabilities for authentication audit logs.
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import Text, and_, cast, desc, func, or_, select
from typing import Optional
from datetime import datetime, timedelta, timezone
import io
from app.core import csv_safe

from app.db.session import get_db
from app.models import AuditLog, User
from app.core.auth import get_current_admin

router = APIRouter()


@router.get("/logs")
async def get_audit_logs(
    event_type: Optional[str] = Query(None),
    success: Optional[bool] = Query(None),
    username: Optional[str] = Query(None),
    q: Optional[str] = Query(None, min_length=1, max_length=200,
                             description="Free text across the actor, the event and what it recorded"),
    days: Optional[int] = Query(None, ge=1, le=365),
    start_date: Optional[str] = Query(None, description="Start date in YYYY-MM-DD format"),
    end_date: Optional[str] = Query(None, description="End date in YYYY-MM-DD format"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """
    Query audit logs with filtering and pagination.
    
    Admin only endpoint.
    Supports date range filtering via start_date/end_date or days parameter.
    """
    # Build query conditions
    conditions = []
    
    # Time range filter - prefer start_date/end_date, fall back to days
    if start_date and end_date:
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            end_dt = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)  # Include end date
            conditions.append(AuditLog.timestamp >= start_dt)
            conditions.append(AuditLog.timestamp < end_dt)
        except ValueError:
            # Invalid date format, fall back to days
            since = datetime.now(timezone.utc) - timedelta(days=days or 7)
            conditions.append(AuditLog.timestamp >= since)
    elif days:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        conditions.append(AuditLog.timestamp >= since)
    else:
        # Default to last 7 days
        since = datetime.now(timezone.utc) - timedelta(days=7)
        conditions.append(AuditLog.timestamp >= since)
    
    # Event type filter
    if event_type and event_type != "all":
        conditions.append(AuditLog.event_type == event_type)
    
    # Success filter
    if success is not None:
        conditions.append(AuditLog.success == success)
    
    # Username filter
    if username:
        conditions.append(AuditLog.username.ilike(f"%{username}%"))

    # Free text.
    #
    # An audit trail nobody can search is one nobody reads, and the question
    # somebody actually arrives with is never "show me event_type=user_deleted".
    # It is "what happened to jsmith's account", or "who touched the boundary",
    # or they have a request id off a complaint and nothing else.
    #
    # `details` is JSON, so it is cast to text and matched whole. That finds a
    # username inside a payload, a request id, a department name, a path.
    # Slower than an indexed column, and correct -- the right trade for a page
    # an administrator opens rarely and reads carefully.
    if q:
        needle = f"%{q.strip()}%"
        conditions.append(or_(
            AuditLog.username.ilike(needle),
            AuditLog.event_type.ilike(needle),
            AuditLog.failure_reason.ilike(needle),
            AuditLog.ip_address.ilike(needle),
            cast(AuditLog.details, Text).ilike(needle),
        ))
    
    # Get total count for pagination
    count_query = select(func.count(AuditLog.id)).where(and_(*conditions))
    count_result = await db.execute(count_query)
    total_count = count_result.scalar() or 0
    
    # Calculate offset from page
    offset = (page - 1) * page_size
    
    # Execute query with pagination
    query = (
        select(AuditLog)
        .where(and_(*conditions))
        .order_by(desc(AuditLog.timestamp))
        .limit(page_size)
        .offset(offset)
    )
    
    result = await db.execute(query)
    logs = result.scalars().all()
    
    # Convert to dict
    logs_data = []
    for log in logs:
        logs_data.append({
            "id": log.id,
            "event_type": log.event_type,
            "success": log.success,
            "username": log.username,
            "ip_address": log.ip_address,
            "user_agent": log.user_agent,
            "session_id": log.session_id,
            "failure_reason": log.failure_reason,
            "timestamp": log.timestamp.isoformat(),
            "details": log.details
        })
    
    return {
        "logs": logs_data,
        "count": len(logs_data),
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "total_pages": (total_count + page_size - 1) // page_size,
        "filters": {
            "event_type": event_type,
            "success": success,
            "username": username,
            "q": q,
            "start_date": start_date,
            "end_date": end_date,
            "days": days
        }
    }


@router.get("/stats")
async def get_audit_stats(
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """
    Get audit log statistics.
    
    Admin only endpoint.
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)
    
    # Total events
    total_result = await db.execute(
        select(func.count(AuditLog.id))
        .where(AuditLog.timestamp >= since)
    )
    total_events = total_result.scalar() or 0
    
    # Successful logins
    success_result = await db.execute(
        select(func.count(AuditLog.id))
        .where(
            and_(
                AuditLog.timestamp >= since,
                AuditLog.event_type == "login_success",
                AuditLog.success == True
            )
        )
    )
    successful_logins = success_result.scalar() or 0
    
    # Failed logins
    failed_result = await db.execute(
        select(func.count(AuditLog.id))
        .where(
            and_(
                AuditLog.timestamp >= since,
                AuditLog.event_type == "login_failed",
                AuditLog.success == False
            )
        )
    )
    failed_logins = failed_result.scalar() or 0
    
    # Logouts
    logout_result = await db.execute(
        select(func.count(AuditLog.id))
        .where(
            and_(
                AuditLog.timestamp >= since,
                AuditLog.event_type == "logout"
            )
        )
    )
    total_logouts = logout_result.scalar() or 0
    
    # Unique users
    unique_result = await db.execute(
        select(func.count(func.distinct(AuditLog.username)))
        .where(
            and_(
                AuditLog.timestamp >= since,
                AuditLog.username.isnot(None)
            )
        )
    )
    unique_users = unique_result.scalar() or 0
    
    # Recent failures (last 24 hours)
    recent_since = datetime.now(timezone.utc) - timedelta(hours=24)
    recent_failures_result = await db.execute(
        select(func.count(AuditLog.id))
        .where(
            and_(
                AuditLog.timestamp >= recent_since,
                AuditLog.success == False
            )
        )
    )
    recent_failures = recent_failures_result.scalar() or 0
    
    return {
        "total_events": total_events,
        "successful_logins": successful_logins,
        "failed_logins": failed_logins,
        "total_logouts": total_logouts,
        "unique_users": unique_users,
        "recent_failures": recent_failures,
        "period_days": days
    }


@router.get("/export")
async def export_audit_logs(
    event_type: Optional[str] = Query(None),
    success: Optional[bool] = Query(None),
    username: Optional[str] = Query(None),
    days: Optional[int] = Query(None, ge=1, le=365),
    start_date: Optional[str] = Query(None, description="Start date in YYYY-MM-DD format"),
    end_date: Optional[str] = Query(None, description="End date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """
    Export audit logs to CSV.
    
    Admin only endpoint.
    Supports date range filtering via start_date/end_date or days parameter.
    """
    # Build query (same as get_audit_logs but no limit)
    conditions = []
    
    # Time range filter - prefer start_date/end_date, fall back to days
    if start_date and end_date:
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            end_dt = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
            conditions.append(AuditLog.timestamp >= start_dt)
            conditions.append(AuditLog.timestamp < end_dt)
        except ValueError:
            since = datetime.now(timezone.utc) - timedelta(days=days or 30)
            conditions.append(AuditLog.timestamp >= since)
    elif days:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        conditions.append(AuditLog.timestamp >= since)
    else:
        since = datetime.now(timezone.utc) - timedelta(days=30)
        conditions.append(AuditLog.timestamp >= since)
    
    if event_type and event_type != "all":
        conditions.append(AuditLog.event_type == event_type)
    
    if success is not None:
        conditions.append(AuditLog.success == success)
    
    if username:
        conditions.append(AuditLog.username.ilike(f"%{username}%"))
    
    query = (
        select(AuditLog)
        .where(and_(*conditions))
        .order_by(desc(AuditLog.timestamp))
    )
    
    result = await db.execute(query)
    logs = result.scalars().all()
    
    # Generate CSV
    output = io.StringIO()
    writer = csv_safe.writer(output)
    
    # Header
    writer.writerow([
        "ID",
        "Timestamp",
        "Event Type",
        "Success",
        "Username",
        "IP Address",
        "User Agent",
        "Session ID",
        "Failure Reason",
        "Details"
    ])
    
    # Data
    for log in logs:
        writer.writerow([
            log.id,
            log.timestamp.isoformat(),
            log.event_type,
            "Yes" if log.success else "No",
            log.username or "",
            log.ip_address or "",
            log.user_agent or "",
            log.session_id or "",
            log.failure_reason or "",
            str(log.details) if log.details else ""
        ])
    
    # Return as downloadable CSV
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=audit_logs_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
        }
    )


@router.get("/verify-integrity")
async def verify_audit_log_integrity(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin)
):
    """
    Verify the audit log hash chain from stored data and the nightly anchors.

    Reports how many entries there are, how many are in the legacy segment
    that predates a verifiable chain (counted, not checked), how many were
    verified, and the first broken entry if there is one. Admin only.
    """
    from app.services.audit_service import AuditService

    report = await AuditService.verify_integrity(db)
    valid = report["integrity_valid"]
    if valid:
        message = f"Audit log chain is intact ({report['verified_entries']} entries verified"
        if report["legacy_entries"]:
            message += f"; {report['legacy_entries']} earlier entries predate verification"
        message += ")"
    else:
        message = f"WARNING: audit log chain is broken at entry {report['first_break']['id']}: " \
                  f"{report['first_break']['reason']}"
    return {
        **report,
        "message": message,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/anchors")
async def list_audit_anchors(
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
):
    """Recent append-only anchors of the request-audit hash-chain head, plus
    whether the live chain head still matches the most recent anchor.

    The anchors (and their matching log lines) let a records officer confirm
    the audit trail hasn't been rewritten even against a full-DB attacker: the
    current head must equal the last anchored head, and each anchor is also in
    the external log stream."""
    from app.models import AuditAnchor, RequestAuditLog

    anchors = (await db.execute(
        select(AuditAnchor).order_by(desc(AuditAnchor.id)).limit(limit)
    )).scalars().all()
    live_head = (await db.execute(
        select(RequestAuditLog.entry_hash)
        .where(RequestAuditLog.entry_hash.isnot(None))
        .order_by(desc(RequestAuditLog.id)).limit(1)
    )).scalar()
    latest = anchors[0] if anchors else None
    # Head matches the last anchor, or has legitimately advanced since (more
    # entries added). A shrinking count or a head that predates the anchor is
    # the suspicious case.
    matches = bool(latest and live_head and latest.head_hash == live_head)

    # The count too: deleting hashed rows from the middle of the chain leaves
    # the head alone. Hashed entries up to the anchored head must number what
    # the anchor recorded; a missing anchored head is itself a mismatch.
    live_count = (await db.execute(
        select(func.count()).select_from(RequestAuditLog)
        .where(RequestAuditLog.entry_hash.isnot(None))
    )).scalar() or 0
    count_matches = None
    count_at_anchor = None
    if latest and latest.head_hash and latest.entry_count is not None:
        anchored_id = (await db.execute(
            select(RequestAuditLog.id)
            .where(RequestAuditLog.entry_hash == latest.head_hash)
            .order_by(RequestAuditLog.id).limit(1)
        )).scalar()
        if anchored_id is not None:
            count_at_anchor = (await db.execute(
                select(func.count()).select_from(RequestAuditLog)
                .where(RequestAuditLog.entry_hash.isnot(None),
                       RequestAuditLog.id <= anchored_id)
            )).scalar() or 0
        count_matches = count_at_anchor == latest.entry_count
    return {
        "live_head": live_head,
        "latest_anchor_head": latest.head_hash if latest else None,
        "head_matches_latest_anchor": matches,
        "live_entry_count": live_count,
        "latest_anchor_entry_count": latest.entry_count if latest else None,
        "entry_count_at_anchor": count_at_anchor,
        # None when there is no anchor to compare with.
        "entry_count_matches_latest_anchor": count_matches,
        "anchors": [
            {"id": a.id, "created_at": a.created_at.isoformat() if a.created_at else None,
             "head_hash": a.head_hash, "entry_count": a.entry_count,
             "auth_head_id": a.auth_head_id, "auth_head_hash": a.auth_head_hash,
             "auth_entry_count": a.auth_entry_count, "auth_legacy_count": a.auth_legacy_count}
            for a in anchors
        ],
    }
