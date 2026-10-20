"""Redirect statistics: who residents were sent to, for which roads, and whether
they followed through.

Each blocked_request_log row is one resident's portal visit, recorded where it
ended (road_blocking.record_visit_end), or a refused API submission. A town
redirects tens to hundreds of residents a month, so the rows in the window are
read once and grouped here, the same way on PostgreSQL and SQLite.
"""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

MAX_POINTS = 2000
UNSPECIFIED = "Unspecified"
_KIND = {"road_based": "Road", "category": "Whole category"}


async def _rows(db, days: int, agency: Optional[str] = None, not_contacted: bool = False):
    from sqlalchemy import select
    from app.models import BlockedRequestLog as B

    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = select(B).where(B.created_at >= since).order_by(B.created_at)
    if agency:
        q = q.where(B.jurisdiction_name == agency)
    if not_contacted:
        # The residents who were turned away and did not reach the agency
        # either: the list worth handing that agency.
        q = q.where(B.contacted.is_(False))
    return (await db.execute(q)).scalars().all()


def _ranked(counter: Counter) -> List[Dict[str, Any]]:
    return [{"label": k, "count": n} for k, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]


async def _previous_total(db, days: int) -> int:
    """Redirects in the window of the same length just before this one."""
    from sqlalchemy import func, select
    from app.models import BlockedRequestLog as B

    end = datetime.now(timezone.utc) - timedelta(days=days)
    start = end - timedelta(days=days)
    return (await db.execute(select(func.count(B.id)).where(
        B.created_at >= start, B.created_at < end))).scalar() or 0


async def redirect_statistics(db, days: int) -> Dict[str, Any]:
    rows = await _rows(db, days)

    by_type: Counter = Counter()
    by_agency: Counter = Counter()
    by_road: Counter = Counter()
    by_service: Counter = Counter()
    agency_contacted: Counter = Counter()
    agency_roads: Dict[str, Counter] = defaultdict(Counter)
    agency_services: Dict[str, Counter] = defaultdict(Counter)
    points: List[Dict[str, Any]] = []
    contacted = 0

    for r in rows:
        agency = r.jurisdiction_name or UNSPECIFIED
        by_type[r.block_type or UNSPECIFIED] += 1
        by_agency[agency] += 1
        by_service[r.service_name or UNSPECIFIED] += 1
        agency_services[agency][r.service_name or UNSPECIFIED] += 1
        if r.road_name:
            by_road[r.road_name] += 1
            agency_roads[agency][r.road_name] += 1
        if r.contacted:
            contacted += 1
            agency_contacted[agency] += 1
        if r.lat is not None and r.long is not None and len(points) < MAX_POINTS:
            points.append({
                "lat": round(r.lat, 5), "lng": round(r.long, 5),
                "agency": agency, "road": r.road_name, "service": r.service_name,
                "kind": r.block_type, "contacted": bool(r.contacted),
                # For the pin's popup: when, how the visit ended, and how the
                # resident got in touch. Nothing about the resident.
                "when": r.created_at.astimezone(timezone.utc).isoformat() if r.created_at else None,
                "ended_by": r.ended_by, "contact_kind": r.contact_kind,
            })

    # Seven-day buckets counted back from today, so the first starts on the
    # period's first day (not the Monday before it) and the last ends today.
    # Zeros included: a gap is information.
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days - 1)
    buckets = (days + 6) // 7
    first = today - timedelta(days=buckets * 7 - 1)
    counts = [0] * buckets
    for r in rows:
        if r.created_at:
            d = r.created_at.astimezone(timezone.utc).date()
            i = (d - first).days // 7
            if 0 <= i < buckets:
                counts[i] += 1
    trend: List[Dict[str, Any]] = [
        {"week": (first + timedelta(days=7 * i)).isoformat(), "count": n} for i, n in enumerate(counts)
    ]

    return {
        "days": days,
        # The window itself, for labelling a chart with the right dates.
        "start": start.isoformat(),
        "end": today.isoformat(),
        "total": len(rows),
        "road_based": by_type.get("road_based", 0),
        "category": by_type.get("category", 0),
        "contacted": contacted,
        "previous_total": await _previous_total(db, days),
        # Kept for clients of the earlier shape.
        "by_jurisdiction": _ranked(by_agency),
        "by_road": _ranked(by_road),
        "by_service": _ranked(by_service),
        # Agency -> its roads and categories, the question a clerk is asking.
        "by_agency": [
            {
                "label": a["label"], "count": a["count"],
                "contacted": agency_contacted.get(a["label"], 0),
                "roads": _ranked(agency_roads.get(a["label"], Counter())),
                "services": _ranked(agency_services.get(a["label"], Counter())),
            }
            for a in _ranked(by_agency)
        ],
        "trend": trend,
        "points": points,
    }


async def redirect_csv(db, days: int, agency: Optional[str] = None, not_contacted: bool = False) -> str:
    rows = await _rows(db, days, agency, not_contacted)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Date (UTC)", "Agency", "Road", "Category", "Kind",
                "Contacted the agency", "Contacted by", "Latitude", "Longitude"])
    for r in rows:
        w.writerow([
            r.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if r.created_at else "",
            _cell(r.jurisdiction_name), _cell(r.road_name), _cell(r.service_name),
            _KIND.get(r.block_type or "", r.block_type or ""),
            "Yes" if r.contacted else "No",
            {"phone": "Phone", "email": "Email", "url": "Website"}.get(r.contact_kind or "", ""),
            f"{r.lat:.4f}" if r.lat is not None else "",
            f"{r.long:.4f}" if r.long is not None else "",
        ])
    return out.getvalue()


def _cell(value: Optional[str]) -> str:
    """A spreadsheet must not run a road name as a formula (CSV injection)."""
    text = value or ""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
