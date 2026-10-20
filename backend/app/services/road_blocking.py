"""Decide whether a report should be redirected, and record it when it is.

Two kinds of redirect, and the statistics page reports them separately because
they mean different things to a clerk:

  * `category` -- the whole service is handled by an outside agency. Nothing
    spatial about it; it applies wherever the resident points.
  * `road_based` -- this particular road belongs to someone else.

Blocking was previously evaluated only in the resident portal's JavaScript, so
a report taken by phone through manual intake, or POSTed straight at the Open311
endpoint, ignored road rules entirely. Deciding it here means every path agrees.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlockedRequestLog, RoadDataStatus, ServiceDefinition
from app.services.road_geometry import (
    DEFAULT_CORRIDOR_METRES,
    resolve_jurisdiction_spatial,
)

logger = logging.getLogger(__name__)


@dataclass
class BlockDecision:
    blocked: bool
    block_type: Optional[str] = None          # "category" | "road_based"
    jurisdiction: Optional[str] = None
    message: str = ""
    contacts: List[Dict[str, str]] = None
    road_name: Optional[str] = None
    # True when `message` is our generated sentence rather than something the
    # clerk wrote. The string is still filled in, because API clients of the 409
    # get only that field and a blank one explains nothing -- but the portal has
    # a heading that already says the same thing, so it uses this to avoid
    # printing "Cranbury Rd is maintained by County DPW" twice in a row.
    message_is_default: bool = False

    def __post_init__(self) -> None:
        if self.contacts is None:
            self.contacts = []


NOT_BLOCKED = BlockDecision(blocked=False)


async def _corridor_metres(db: AsyncSession) -> float:
    """Per-town corridor half-width. A dense borough and a rural township want
    different numbers, and it also has to absorb disagreement between the road
    data and whatever basemap the resident is looking at."""
    try:
        from sqlalchemy import select

        status = (await db.execute(select(RoadDataStatus).limit(1))).scalar_one_or_none()
        if status and status.corridor_metres:
            return float(status.corridor_metres)
    except Exception as exc:
        # Said out loud. This was a bare `except Exception: pass`, and what it
        # silently discarded is the town's own corridor width -- so a failure
        # here quietly substitutes DEFAULT_CORRIDOR_METRES and changes which
        # residents get redirected to the county instead of filing a report. A
        # town that widened its corridor because the default was turning people
        # away would see the default come back, with nothing in the log at any
        # level to connect the two.
        logger.warning(
            "[Roads] could not read the town's corridor width (%s); falling back to "
            "the %sm default, which may change block/allow decisions",
            str(exc)[:200], DEFAULT_CORRIDOR_METRES)
    return float(DEFAULT_CORRIDOR_METRES)


async def evaluate(
    db: AsyncSession,
    service: ServiceDefinition,
    lat: Optional[float],
    lng: Optional[float],
) -> BlockDecision:
    """Should this report be redirected instead of filed?

    Fails open on every path. A missing config, an unreachable road table, a
    pin with no coordinates, an unexpected error -- all return "not blocked".
    Turning a resident away who should have been able to report is the worst
    outcome this code can produce and there is no override for them.
    """
    try:
        mode = (service.routing_mode or "township").lower()
        config: Dict[str, Any] = service.routing_config or {}

        if mode == "third_party":
            contacts = config.get("contacts") or []
            # There is no separate agency-name field on this mode, only contacts,
            # so fall back to the first contact's name. "Another agency" reads as
            # the system not knowing, when the clerk did in fact say who.
            first = contacts[0] if contacts and isinstance(contacts[0], dict) else {}
            name = (
                config.get("third_party_name")
                or (first.get("name") or "").strip()
                or "Another agency"
            )
            return BlockDecision(
                blocked=True,
                block_type="category",
                jurisdiction=name,
                # Never empty: API clients of the 409 get only this string, and a
                # blank one tells a resident nothing about why they were stopped.
                message=config.get("message") or f"This service is handled by {name}.",
                message_is_default=not (config.get("message") or "").strip(),
                contacts=contacts,
            )

        if mode != "road_based":
            return NOT_BLOCKED

        radius = await _corridor_metres(db)
        match = await resolve_jurisdiction_spatial(db, config, lat, lng, radius_m=radius)
        if match is None:
            return NOT_BLOCKED

        return BlockDecision(
            blocked=True,
            block_type="road_based",
            jurisdiction=match.name,
            message=match.message or f"This road is maintained by {match.name}.",
            message_is_default=not (match.message or "").strip(),
            contacts=match.contacts or [],
            road_name=match.matched_road,
        )
    except Exception as exc:
        logger.warning("block evaluation failed, allowing the report through: %s", exc)
        return NOT_BLOCKED


async def record(
    db: AsyncSession,
    decision: BlockDecision,
    service: ServiceDefinition,
    lat: Optional[float],
    lng: Optional[float],
) -> None:
    """Log a redirect so the town can count them.

    Not a ServiceRequest: nobody works this, and it must never surface in a
    queue, a feed, an export or the public map. But twenty redirects a month on
    one road is either evidence for a conversation with the county or a sign the
    config is wrong, and without this row there is no way to know either.

    Never raises -- failing to log a redirect must not turn into a 500 on top of
    an already-unhappy resident interaction.
    """
    if not decision.blocked:
        return
    try:
        db.add(BlockedRequestLog(
            service_code=service.service_code,
            service_name=service.service_name,
            jurisdiction_name=decision.jurisdiction,
            road_name=decision.road_name,
            block_type=decision.block_type,
            lat=lat,
            long=lng,
            ended_by="submit_refused",
        ))
        await db.commit()
    except Exception as exc:
        logger.warning("could not record blocked request: %s", exc)
        try:
            await db.rollback()
        except Exception:
            pass


# ------------------------------------------------------------- portal visits

VISIT_ENDINGS = ("left", "back", "contact", "filed")
CONTACT_KINDS = ("phone", "email", "url")


async def record_visit_end(
    db: AsyncSession,
    *,
    visit_id: str,
    service: ServiceDefinition,
    lat: Optional[float],
    lng: Optional[float],
    ended_by: str,
    contact_kind: Optional[str] = None,
) -> bool:
    """Keep one row per portal visit, describing where it ended. True if counted.

    The portal shows a redirect as soon as a pin lands on another agency's road
    and does not let the resident submit there, so counting refused submissions
    (record() above) counted almost nothing. Instead the portal reports the pin
    that was showing whenever a visit ends -- the tab hidden or closed, Back,
    a click on the agency's phone, email or website, or a report filed -- and
    the LAST report for a visit wins:

      * blocked there  -> this visit is a redirect (one row, updated in place);
      * not blocked, or a report was filed -> it was not; any row for the visit
        is removed. Dragging a pin across three county roads and onto a town
        road, then filing, counts as nothing.

    The decision is re-made here from the pin, never taken from the browser, so
    the agency and road recorded are the town's own rules. A contact click is
    sticky: once a visit contacted the agency it stays marked.
    """
    from sqlalchemy import delete, select as _select

    decision = NOT_BLOCKED if ended_by == "filed" else await evaluate(db, service, lat, lng)
    existing = (await db.execute(
        _select(BlockedRequestLog).where(BlockedRequestLog.visit_id == visit_id)
        .order_by(BlockedRequestLog.id))).scalars().all()
    try:
        if not decision.blocked:
            if existing:
                await db.execute(delete(BlockedRequestLog).where(BlockedRequestLog.visit_id == visit_id))
                await db.commit()
            return False

        row = existing[0] if existing else BlockedRequestLog(visit_id=visit_id)
        for extra in existing[1:]:
            await db.delete(extra)
        row.service_code = service.service_code
        row.service_name = service.service_name
        row.jurisdiction_name = decision.jurisdiction
        row.road_name = decision.road_name
        row.block_type = decision.block_type
        # A whole-category redirect is not about a place; keep the pin anyway
        # if there was one, it is where the resident was standing.
        row.lat, row.long = lat, lng
        row.ended_by = ended_by
        if ended_by == "contact":
            row.contacted = True
            row.contact_kind = contact_kind if contact_kind in CONTACT_KINDS else None
        if not existing:
            db.add(row)
        await db.commit()
        return True
    except Exception as exc:  # never an error page for a resident walking away
        logger.warning("could not record a redirect visit: %s", exc)
        try:
            await db.rollback()
        except Exception:
            pass
        return False
