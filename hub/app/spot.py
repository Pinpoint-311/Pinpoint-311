"""What a resident can report at a spot, and who ends up handling it.

Free of HTTP so the rules test alone: the caller fetches each member's
categories (GET /api/services/) and the owning member's own routing answer
(POST /api/road-check) and hands them in.

The resident only ever sees one list of problems per spot. It is the town's
own categories plus the county member's categories the town does not already
have; county categories that are about roads appear only on or near a road
the county owns. Nothing in the list says who handles a tile: that is decided
when the report is filed (plan()).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .config import HubConfig
from .geo import GeoIndex
from .routing import decide


@dataclass
class Spot:
    status: str  # "member" | "non_member" | "outside"
    municipality: Optional[str] = None
    town: Optional[str] = None  # member id when status == "member"
    road_name: Optional[str] = None
    road_distance_m: Optional[float] = None
    road_member: Optional[str] = None  # member that owns the road under the pin
    road_agency: Optional[str] = None


def locate(cfg: HubConfig, geo: GeoIndex, lat: float, lng: float) -> Spot:
    if not cfg.county.contains(lat, lng):
        return Spot(status="outside")
    muni = geo.municipality_at(lat, lng)
    if muni is None:
        return Spot(status="outside")
    road = geo.nearest_road(lat, lng, cfg.geodata.road_distance_m)
    sp = Spot(status="non_member", municipality=muni)
    mid = cfg.member_for_municipality(muni)
    if mid:
        sp.status, sp.town = "member", mid
    if road:
        sp.road_name, sp.road_distance_m = road.name, road.distance_m
        owner = cfg.road_owners.get(road.owner_code or "")
        if owner:
            sp.road_member, sp.road_agency = owner.member, owner.agency
    return sp


def extra_member(cfg: HubConfig, sp: Spot) -> Optional[str]:
    """The member whose categories are added to the town's: the county member."""
    county = cfg.county_member()
    if sp.status == "outside" or not county or county == sp.town:
        return None
    return county


def merge(cfg: HubConfig, sp: Spot, lists: Dict[str, List[Dict[str, Any]]]) -> List[Tuple[str, Dict[str, Any]]]:
    """One list of (member, category) for the spot, de-duplicated.

    `lists` holds each member's categories in Pinpoint's own shape. The town's
    come first, all of them. Then the county member's, minus any whose code
    (after category_aliases) the town already has, and minus its road
    categories unless the pin is on or near a road the county owns.
    """
    tiles: List[Tuple[str, Dict[str, Any]]] = []
    seen = set()
    if sp.town:
        for s in lists.get(sp.town) or []:
            tiles.append((sp.town, s))
            seen.add(cfg.canonical_code(str(s["service_code"])))
    extra = extra_member(cfg, sp)
    if extra:
        road_codes = set(cfg.members[extra].road_categories)
        on_its_road = sp.road_member == extra
        for s in lists.get(extra) or []:
            code = str(s["service_code"])
            if code in road_codes and not on_its_road:
                continue
            canon = cfg.canonical_code(code)
            if canon in seen:
                continue
            seen.add(canon)
            tiles.append((extra, s))
    return tiles


def members_for(cfg: HubConfig, sp: Spot) -> List[str]:
    out = [sp.town] if sp.town else []
    extra = extra_member(cfg, sp)
    if extra:
        out.append(extra)
    return out


def find_tile(tiles: List[Tuple[str, Dict[str, Any]]], code: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    for mid, s in tiles:
        if s["service_code"] == code:
            return mid, s
    return None


def map_code(cfg: HubConfig, from_member: str, code: str, to_member: str,
             to_codes: List[str]) -> Optional[str]:
    """The category `to_member` files a `from_member` report under, if it has one.

    Same code first (after category_aliases), then the road_owners category
    maps for that member, then its default category. Only codes the member
    really has are returned.
    """
    have = set(to_codes)
    if code in have:
        return code
    canon = cfg.canonical_code(code)
    for c in to_codes:
        if cfg.canonical_code(c) == canon:
            return c
    for owner in cfg.road_owners.values():
        if owner.member == to_member:
            target = owner.target_code(from_member, code)
            if target and target in have:
                return target
    return None


@dataclass
class Plan:
    """Where a report of `code` at a point goes.

    action "file": filed with `member` under `service_code`, silently.
    action "redirect": nobody in the service can take it; `redirect` holds the
    jurisdiction, message and contacts the portal's RedirectNotice shows.
    action "none": the code is not offered at this spot.
    """
    action: str
    member: Optional[str] = None
    service_code: Optional[str] = None
    reason: str = "local"  # local | town_rule | road_owner
    redirect: Dict[str, Any] = field(default_factory=dict)
    tile_member: Optional[str] = None


def _agency_redirect(cfg: HubConfig, agency_id: str, road_name: Optional[str]) -> Dict[str, Any]:
    a = cfg.agencies[agency_id]
    return {
        "block_type": "road_based",
        "jurisdiction": a.name,
        "message": a.note or f"This road is maintained by {a.name}.",
        "message_is_default": not a.note,
        "contacts": [{"name": a.name, "phone": a.phone, "url": a.url, "email": None}],
        "road": road_name,
    }


def town_redirect(answer: Dict[str, Any]) -> Dict[str, Any]:
    from .pinpoint import _clean_contacts
    return {
        "block_type": str(answer.get("block_type") or "road_based")[:40],
        "jurisdiction": (str(answer.get("jurisdiction"))[:200] if answer.get("jurisdiction") else None),
        "message": str(answer.get("message") or "")[:1000],
        "message_is_default": bool(answer.get("message_is_default")),
        "contacts": _clean_contacts(answer.get("contacts")),
        "road": (str(answer.get("road"))[:200] if answer.get("road") else None),
    }


def plan(cfg: HubConfig, geo: GeoIndex, sp: Spot, tiles: List[Tuple[str, Dict[str, Any]]],
         code: str, lat: float, lng: float, town_answer: Optional[Dict[str, Any]],
         codes_of: Dict[str, List[str]]) -> Plan:
    """Decide who handles `code` at the point.

    1. The owning member's own routing rule (its /api/road-check answer).
       A redirect to a participating member is followed silently, under that
       member's matching category. A redirect anywhere else is shown.
    2. No rule there: the hub's road data (routing.decide): a road category
       on a road another member owns goes to that member; on a road an agency
       owns (state highway, toll road) the resident is shown the agency.
    3. Otherwise the owning member keeps it.

    `codes_of` maps member id -> the category codes that member has.
    """
    tile = find_tile(tiles, code)
    if tile is None:
        return Plan(action="none")
    mid, svc = tile
    if town_answer and town_answer.get("blocked"):
        target = cfg.member_for_name(town_answer.get("jurisdiction"))
        if target and target != mid:
            to_code = map_code(cfg, mid, code, target, codes_of.get(target) or [])
            if to_code:
                return Plan(action="file", member=target, service_code=to_code, reason="town_rule",
                            tile_member=mid)
        if target != mid:
            return Plan(action="redirect", redirect=town_redirect(town_answer), tile_member=mid)
    d = decide(cfg, geo, mid, code, lat, lng)
    if d.action == "agency":
        return Plan(action="redirect", redirect=_agency_redirect(cfg, d.agency["id"], sp.road_name),
                    tile_member=mid)
    if d.member != mid and d.service_code in (codes_of.get(d.member) or []):
        return Plan(action="file", member=d.member, service_code=d.service_code, reason="road_owner",
                    tile_member=mid)
    return Plan(action="file", member=mid, service_code=code, reason="local", tile_member=mid)
