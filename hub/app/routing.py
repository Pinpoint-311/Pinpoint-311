"""Who handles a report: the location rules, free of HTTP so they test alone."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from .config import HubConfig
from .geo import GeoIndex, RoadHit


def member_public(cfg: HubConfig, mid: str) -> Dict[str, Any]:
    m = cfg.members[mid]
    return {
        "id": mid, "display_name": m.display_name, "color": m.color,
        "public_url": m.public_url, "phone": m.phone, "is_county": m.is_county,
    }


def _road_public(road: Optional[RoadHit]) -> Optional[Dict[str, Any]]:
    if road is None:
        return None
    return {"name": road.name, "owner_code": road.owner_code, "distance_m": road.distance_m}


def resolve(cfg: HubConfig, geo: GeoIndex, lat: float, lng: float) -> Dict[str, Any]:
    """Where is this point, and who can take a report there?

    status: "member" | "non_member" | "outside".
    road_offer: a member that owns the road under the pin when the town itself
    is not that member (a county road in a non-member town, chiefly).
    """
    muni = geo.municipality_at(lat, lng)
    road = geo.nearest_road(lat, lng, cfg.geodata.road_distance_m)
    out: Dict[str, Any] = {"municipality": muni, "road": _road_public(road), "road_offer": None}
    if muni is None:
        out["status"] = "outside"
        return out

    mid = cfg.member_for_municipality(muni)
    if mid:
        out["status"] = "member"
        out["member"] = member_public(cfg, mid)
    else:
        out["status"] = "non_member"
        nm = cfg.non_members.get(muni)
        out["non_member"] = (nm.model_dump() if nm else {"display_name": muni})

    if road and road.owner_code and road.owner_code in cfg.road_owners:
        owner = cfg.road_owners[road.owner_code]
        if owner.member and owner.member != mid and cfg.members[owner.member].road_categories:
            out["road_offer"] = {
                **member_public(cfg, owner.member),
                "road_categories": list(cfg.members[owner.member].road_categories),
                "road_name": road.name,
            }
    return out


def allowed_members(cfg: HubConfig, geo: GeoIndex, lat: float, lng: float) -> Dict[str, str]:
    """Members a resident may pick categories from at this point -> why."""
    r = resolve(cfg, geo, lat, lng)
    allowed: Dict[str, str] = {}
    if r["status"] == "member":
        allowed[r["member"]["id"]] = "municipality"
    if r.get("road_offer"):
        allowed.setdefault(r["road_offer"]["id"], "road")
    return allowed


@dataclass
class Decision:
    action: str  # "file" | "agency"
    member: Optional[str] = None
    service_code: Optional[str] = None
    reason: str = "local"  # "local" | "road_owner"
    road: Optional[Dict[str, Any]] = None
    agency: Optional[Dict[str, Any]] = None
    from_member: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def public(self, cfg: HubConfig) -> Dict[str, Any]:
        out: Dict[str, Any] = {"action": self.action, "reason": self.reason, "road": self.road}
        if self.action == "file":
            out["member"] = member_public(cfg, self.member)
            out["service_code"] = self.service_code
            out["changed"] = self.member != self.from_member
        else:
            out["agency"] = self.agency
        return out


def decide(cfg: HubConfig, geo: GeoIndex, member_id: str, service_code: str,
           lat: float, lng: float) -> Decision:
    """The final destination for a category picked at a point.

    Only a road category triggers the road check, so a "missed trash pickup"
    next to a county road stays with the town.
    """
    member = cfg.members[member_id]
    if service_code in member.road_categories:
        road = geo.nearest_road(lat, lng, cfg.geodata.road_distance_m)
        if road and road.owner_code and road.owner_code in cfg.road_owners:
            owner = cfg.road_owners[road.owner_code]
            if owner.agency:
                a = cfg.agencies[owner.agency]
                return Decision(action="agency", reason="road_owner", road=_road_public(road),
                                agency={"id": owner.agency, **a.model_dump()}, from_member=member_id)
            if owner.member and owner.member != member_id:
                code = owner.target_code(member_id, service_code)
                if code:
                    return Decision(action="file", member=owner.member, service_code=code,
                                    reason="road_owner", road=_road_public(road), from_member=member_id)
    return Decision(action="file", member=member_id, service_code=service_code,
                    reason="local", from_member=member_id)
