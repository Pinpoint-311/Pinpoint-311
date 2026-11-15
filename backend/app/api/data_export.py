"""
Data Export API

Provides endpoints for municipalities to export their 311 request data
in various formats (CSV, JSON, GeoJSON) for reporting and integration.
"""

from app.core import csv_safe
import io
import json
import logging
from datetime import datetime, timezone
from typing import Optional, List
from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models import ServiceRequest, User, SystemSettings
from app.core.auth import get_current_admin, get_current_staff
from app.core.encryption import decrypt_pii

router = APIRouter(prefix="/export", tags=["data-export"])


def format_datetime(dt: Optional[datetime]) -> str:
    """Format datetime for export."""
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def safe_decrypt(encrypted_value: Optional[str]) -> str:
    """Safely decrypt PII, returning empty string on failure."""
    if not encrypted_value:
        return ""
    try:
        return decrypt_pii(encrypted_value)
    except Exception:
        return "[encrypted]"


async def get_requests_for_export(
    db: AsyncSession,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    status: Optional[str] = None,
    service_code: Optional[str] = None
) -> List[ServiceRequest]:
    """Fetch requests with optional filters."""
    from sqlalchemy.orm import selectinload

    # Eager-loaded, like the research export (research.py). The shared row
    # builder reads req.comments always and req.audit_logs for the friction
    # metrics, and a lazy load on an AsyncSession instance raises
    # MissingGreenlet -- so without these, any non-empty export 500s.
    query = (
        select(ServiceRequest)
        .options(
            selectinload(ServiceRequest.comments),
            selectinload(ServiceRequest.audit_logs),
        )
        .order_by(ServiceRequest.requested_datetime.desc())
    )

    conditions = [ServiceRequest.deleted_at.is_(None)]  # Exclude soft-deleted
    if start_date:
        conditions.append(ServiceRequest.requested_datetime >= start_date)
    if end_date:
        conditions.append(ServiceRequest.requested_datetime <= end_date)
    if status:
        conditions.append(ServiceRequest.status == status)
    if service_code:
        conditions.append(ServiceRequest.service_code == service_code)
    
    if conditions:
        query = query.where(and_(*conditions))
    
    result = await db.execute(query)
    return result.scalars().all()


def export_audit_details(
    *, format: str, row_count: int,
    start_date=None, end_date=None,
    status: Optional[str] = None, service_code: Optional[str] = None,
    include_pii: bool = False,
) -> dict:
    """The audit-log `details` for a bulk export.

    A pure function so the shape is testable: it must say how much left and
    under what filters, and must never carry record contents. The staff export
    always includes the operational columns (exact address, staff notes, raw
    description) — that fact is recorded explicitly rather than inferred.
    """
    return {
        "format": format,
        "row_count": row_count,
        "filters": {
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None,
            "status": status or "all",
            "service_code": service_code or "all",
        },
        "include_pii": include_pii,
        "operational_columns": True,
    }


# NOTE: the former request_to_dict / request_to_geojson_feature helpers were
# removed — staff exports now build rows via the shared
# app.api.research.build_dataset_row, so the staff and research schemas cannot
# drift apart. Operational and PII columns are added there behind the same
# admin-gated, audit-logged opt-in as before.


@router.get("/requests")
async def export_requests(
    format: str = Query("csv", description="Export format: csv, json, or geojson"),
    start_date: Optional[datetime] = Query(None, description="Start date filter"),
    end_date: Optional[datetime] = Query(None, description="End date filter"),
    status: Optional[str] = Query(None, description="Status filter"),
    service_code: Optional[str] = Query(None, description="Service code filter"),
    include_pii: bool = Query(False, description="Include reporter PII (name, email, phone). Defaults off; explicit opt-in is audit-logged."),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin)
):
    """
    Export 311 requests as CSV, JSON, or GeoJSON.

    - **format**: csv, json, or geojson
    - **start_date**: Optional start date filter (YYYY-MM-DD)
    - **end_date**: Optional end date filter (YYYY-MM-DD)
    - **status**: Optional status filter (open, in_progress, closed)
    - **include_pii**: Include reporter PII or redact it (default: false — must be explicitly requested)

    Admin only. This is the whole-database row-level export — exact addresses,
    raw descriptions, staff notes — and any staff account holding it is one
    compromised password away from a bulk disclosure. Staff still have the
    aggregate statistics export; every call here is audit-logged.
    """
    # Bulk PII exfiltration is a sensitive action — admin only.
    if include_pii and current_user.role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Bulk exports that include resident PII require an admin account.",
        )

    requests = await get_requests_for_export(db, start_date, end_date, status, service_code)

    # EVERY bulk export leaves a trace, not just the PII ones. "Which records
    # left this building, when, and who took them" is the first question an
    # audit of a records process asks, and a non-PII export still carries exact
    # addresses, staff notes and raw descriptions. Details name counts and
    # filters only — never record contents.
    try:
        from app.services.audit_service import AuditService
        await AuditService.log_event(
            db,
            event_type="records_export",
            success=True,
            username=current_user.username,
            user_id=getattr(current_user, "id", None),
            details=export_audit_details(
                format=format,
                row_count=len(requests),
                start_date=start_date,
                end_date=end_date,
                status=status,
                service_code=service_code,
                include_pii=include_pii,
            ),
        )
    except Exception as e:
        logging.getLogger(__name__).warning(f"Failed to write export audit log: {e}")
    
    # Get township name for filename
    settings_result = await db.execute(select(SystemSettings).order_by(SystemSettings.id).limit(1))
    settings = settings_result.scalar_one_or_none()
    township_name = settings.township_name.replace(" ", "_") if settings else "township"
    
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    
    # Staff exports use the SAME analytical schema as the research export (one
    # shared row builder, so the two can never drift apart), plus the operational
    # columns staff need — exact address/coordinates, assignee, staff notes and
    # the raw description. PII remains behind the existing explicit, admin-gated,
    # audit-logged opt-in; nothing here widens who can see it.
    #
    # DECISION — this export honors the research pack switches. A pack an admin
    # switched off is never computed here either: no sentiment score over the
    # resident's text, no Census/CDC/weather call, and its columns are dropped
    # from the file. Rationale: the analytical pack fields are research-only
    # characterizations, and data generated "just for the staff file" exists all
    # the same — it can be pulled into a public-records request the moment it is
    # produced or saved. The OPERATIONAL columns (raw description, exact address,
    # assignee, staff notes) and the underlying operational records (intake
    # moderation flags, AI triage) are unaffected: they are governed by their own
    # feature switches and remain available in the app regardless of pack state.
    from app.api.research import (
        OPERATIONAL_COLUMNS, PII_COLUMNS,
        allowed_research_columns, build_dataset_row, build_equity_map, enabled_packs,
    )

    packs = enabled_packs(settings)
    export_columns = list(allowed_research_columns(settings)) + list(OPERATIONAL_COLUMNS)
    if include_pii:
        export_columns += list(PII_COLUMNS)

    # Census/CDC-SVI/weather enrichment, resolved once up front (async) — and
    # skipped entirely for packs the admin turned off.
    equity_map = await build_equity_map(requests, "exact", packs)

    _allowed = set(export_columns)

    def _row(req):
        row = build_dataset_row(
            req, equity_map.get(req.id, {}), "exact",
            packs=packs, operational=True, include_pii=include_pii,
        )
        # Off-pack keys are None (never computed), but the JSON/GeoJSON formats
        # dump the dict as-is — filter so switched-off columns don't ship at all.
        return {k: v for k, v in row.items() if k in _allowed}

    if format.lower() == "csv":
        # Generate CSV
        output = io.StringIO()

        if requests:
            writer = csv_safe.DictWriter(output, fieldnames=export_columns, extrasaction="ignore")
            writer.writeheader()

            for req in requests:
                writer.writerow(_row(req))

        output.seek(0)
        
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename={township_name}_requests_{timestamp}.csv"
            }
        )
    
    elif format.lower() == "json":
        # Generate JSON
        data = {
            "export_info": {
                "township": settings.township_name if settings else "Unknown",
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "exported_by": current_user.full_name,
                "total_records": len(requests),
                "filters": {
                    "start_date": start_date.isoformat() if start_date else None,
                    "end_date": end_date.isoformat() if end_date else None,
                    "status": status,
                    "service_code": service_code,
                    "pii_included": include_pii
                }
            },
            "requests": [_row(req) for req in requests]
        }
        
        json_str = json.dumps(data, indent=2)
        
        return StreamingResponse(
            iter([json_str]),
            media_type="application/json",
            headers={
                "Content-Disposition": f"attachment; filename={township_name}_requests_{timestamp}.json"
            }
        )
    
    elif format.lower() == "geojson":
        # Generate GeoJSON
        geojson = {
            "type": "FeatureCollection",
            "properties": {
                "township": settings.township_name if settings else "Unknown",
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "total_features": len(requests)
            },
            "features": [
                {
                    "type": "Feature",
                    "geometry": (
                        {"type": "Point", "coordinates": [req.long, req.lat]}
                        if req.lat is not None and req.long is not None else None
                    ),
                    # Coordinates live in the geometry, so drop the duplicates.
                    "properties": {
                        k: v for k, v in _row(req).items()
                        if k not in ("latitude", "longitude", "latitude_exact", "longitude_exact")
                    },
                }
                for req in requests
            ]
        }
        
        json_str = json.dumps(geojson, indent=2)
        
        return StreamingResponse(
            iter([json_str]),
            media_type="application/geo+json",
            headers={
                "Content-Disposition": f"attachment; filename={township_name}_requests_{timestamp}.geojson"
            }
        )
    
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported format: {format}. Use csv, json, or geojson.")


@router.get("/statistics")
async def export_statistics(
    start_date: Optional[datetime] = Query(None, description="Start date filter"),
    end_date: Optional[datetime] = Query(None, description="End date filter"),
    format: str = Query("json", description="Export format: csv or json"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_staff)
):
    """
    Export aggregated statistics as CSV or JSON.
    
    Includes:
    - Request counts by status
    - Request counts by category
    - Request counts by department
    - Average resolution time
    - Requests per day/week/month
    
    Requires staff or admin authentication.
    """
    # Build date filter
    conditions = []
    if start_date:
        conditions.append(ServiceRequest.created_at >= start_date)
    if end_date:
        conditions.append(ServiceRequest.created_at <= end_date)
    
    # The department is eager-loaded, and the identical hazard is documented
    # twenty lines above, in get_requests_for_export. It was missed here: the
    # loop below reads `req.assigned_department.name`, which on an AsyncSession
    # instance is a lazy load and raises
    #
    #     MissingGreenlet: greenlet_spawn has not been called
    #
    # so GET /api/export/statistics 500ed on any non-empty dataset -- which is
    # every deployment that has ever received a report. The frontend has a live
    # button for it, so this was a user-visible 500 on the happy path.
    from sqlalchemy.orm import selectinload

    base_query = (
        select(ServiceRequest)
        .options(selectinload(ServiceRequest.assigned_department))
        .where(ServiceRequest.deleted_at.is_(None))
    )
    if conditions:
        base_query = base_query.where(and_(*conditions))
    
    # Get all requests in range
    result = await db.execute(base_query)
    requests = result.scalars().all()
    
    # Calculate statistics
    total = len(requests)
    by_status = {}
    by_category = {}
    by_department = {}
    resolution_times = []
    
    for req in requests:
        # By status
        by_status[req.status] = by_status.get(req.status, 0) + 1
        
        # By category (service_name)
        cat_name = req.service_name or "Unknown"
        by_category[cat_name] = by_category.get(cat_name, 0) + 1
        
        # By department
        dept_name = req.assigned_department.name if req.assigned_department else "Unassigned"
        by_department[dept_name] = by_department.get(dept_name, 0) + 1
        
        # Resolution time
        if req.closed_datetime and req.requested_datetime:
            resolution_times.append((req.closed_datetime - req.requested_datetime).total_seconds() / 3600)  # hours
    
    avg_resolution_hours = sum(resolution_times) / len(resolution_times) if resolution_times else 0
    
    # Get township info
    settings_result = await db.execute(select(SystemSettings).order_by(SystemSettings.id).limit(1))
    settings = settings_result.scalar_one_or_none()
    township_name = settings.township_name.replace(" ", "_") if settings else "township"
    
    stats = {
        "export_info": {
            "township": settings.township_name if settings else "Unknown",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "exported_by": current_user.full_name,
            "date_range": {
                "start": start_date.isoformat() if start_date else "all time",
                "end": end_date.isoformat() if end_date else "present"
            }
        },
        "summary": {
            "total_requests": total,
            "average_resolution_hours": round(avg_resolution_hours, 2),
            "resolved_count": len(resolution_times)
        },
        "by_status": by_status,
        "by_category": by_category,
        "by_department": by_department
    }
    
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    
    if format.lower() == "json":
        json_str = json.dumps(stats, indent=2)
        return StreamingResponse(
            iter([json_str]),
            media_type="application/json",
            headers={
                "Content-Disposition": f"attachment; filename={township_name}_statistics_{timestamp}.json"
            }
        )
    
    elif format.lower() == "csv":
        output = io.StringIO()
        writer = csv_safe.writer(output)
        
        # Summary section
        writer.writerow(["Pinpoint 311 Statistics Export"])
        writer.writerow(["Township", settings.township_name if settings else "Unknown"])
        writer.writerow(["Exported At", datetime.now(timezone.utc).isoformat()])
        writer.writerow(["Date Range", f"{start_date or 'All time'} to {end_date or 'Present'}"])
        writer.writerow([])
        
        # Summary stats
        writer.writerow(["Summary Statistics"])
        writer.writerow(["Total Requests", total])
        writer.writerow(["Average Resolution (hours)", round(avg_resolution_hours, 2)])
        writer.writerow(["Resolved Count", len(resolution_times)])
        writer.writerow([])
        
        # By status
        writer.writerow(["Requests by Status"])
        writer.writerow(["Status", "Count"])
        for status, count in by_status.items():
            writer.writerow([status, count])
        writer.writerow([])
        
        # By category
        writer.writerow(["Requests by Category"])
        writer.writerow(["Category", "Count"])
        for cat, count in sorted(by_category.items(), key=lambda x: x[1], reverse=True):
            writer.writerow([cat, count])
        writer.writerow([])
        
        # By department
        writer.writerow(["Requests by Department"])
        writer.writerow(["Department", "Count"])
        for dept, count in sorted(by_department.items(), key=lambda x: x[1], reverse=True):
            writer.writerow([dept, count])
        
        output.seek(0)
        
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename={township_name}_statistics_{timestamp}.csv"
            }
        )
    
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported format: {format}. Use csv or json.")
