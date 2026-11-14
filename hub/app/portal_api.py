"""The resident portal's own /api calls, answered for the participating towns.

The hub serves the normal Pinpoint portal build (the bundle every town
serves) with `location_first` switched on. The portal then calls the same
endpoints it calls on a town, and these routes answer them in the same shapes:

- settings and map config: the front-door member's (the county's), with the
  flag, the county outline and every participating town's outline added;
- categories for a spot: one merged list (spot.merge);
- road check and submit: the owning town's own routing rule first, then the
  hub's road data (spot.plan); the report is filed through the town's keyed
  GeoReport v2 endpoint;
- the tracker: every sharing town's public list merged, and a request's
  detail, comments and history relayed to the town that has it.

Explicit routes only. Nothing the browser sends beyond the fields read here is
passed on: never its cookies, Authorization header or any key, and its address
only as the single X-Forwarded-For entry the towns rate-limit on.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError, field_validator

from .media import MediaError, sniff, validate_photos
from .pinpoint import UpstreamError, _json, county_lang
from .spot import Spot, locate, members_for, merge, plan

log = logging.getLogger("hub.portal")

_SRID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$")
_LANG = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
HANDLE_PREFIX = "screened:"
PORTAL_SUBMIT = "/api/open311/v2/portal/requests"
# The portal sends photos as picked (a phone photo can be several MB) when a
# pick-time handle cannot be used, so the per-photo cap is the town's, not 2.5 MB.
PORTAL_PHOTO_BYTES = 12 * 1024 * 1024
# The whole report, photos inline, goes to the town as one body, and a town
# takes 13 MB at most (its proxy and its backend both cap there).
PORTAL_SUBMIT_MAX = 13 * 1024 * 1024
# Reports and photo checks hold their bodies in memory (several copies while
# photos are decoded): only this many at once; the rest wait, then get a 503.
HEAVY_SLOTS = 4
HEAVY_WAIT = 15.0
_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}


def detail(status: int, message: Union[str, Dict[str, Any]], headers: Optional[dict] = None) -> JSONResponse:
    """Errors in the shape the portal's api client reads ({"detail": ...})."""
    return JSONResponse({"detail": message}, status_code=status, headers=headers)


class PortalCreateIn(BaseModel):
    """The portal's ServiceRequestCreate. Unknown fields (matched_asset,
    is_public, ...) are ignored rather than refused: they mean nothing here."""
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    service_code: str = Field(min_length=1, max_length=50)
    description: str = Field(min_length=10, max_length=4000)
    address: Optional[str] = Field(None, max_length=500)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    long: Optional[float] = Field(None, ge=-180, le=180)
    first_name: Optional[str] = Field(None, max_length=100)
    last_name: Optional[str] = Field(None, max_length=100)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(None, max_length=40, pattern=r"^[0-9+()\-.\s xX]*$")
    preferred_language: Optional[str] = Field("en", max_length=12)
    media_urls: List[str] = Field(default_factory=list, max_length=3)
    custom_fields: Dict[str, Union[str, List[str]]] = Field(default_factory=dict)

    @field_validator("email", "first_name", "last_name", "phone", "address", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("custom_fields")
    @classmethod
    def _bounds(cls, v):
        if len(v) > 50:
            raise ValueError("too many answers")
        for k, val in v.items():
            vals = val if isinstance(val, list) else [val]
            if len(k) > 200 or len(vals) > 50 or any(not isinstance(x, str) or len(x) > 1000 for x in vals):
                raise ValueError("answer too long")
        return v


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    content: str = Field(min_length=1, max_length=2000)


class RoadCheckIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    service_code: str = Field(min_length=1, max_length=50)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    long: Optional[float] = Field(None, ge=-180, le=180)


class BoundedCache:
    """Small insertion-ordered map with a size cap and an age limit."""

    def __init__(self, size: int, ttl: float):
        self.size, self.ttl = size, ttl
        self.items: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()

    def put(self, key: str, value: Any) -> None:
        self.items[key] = (time.monotonic(), value)
        self.items.move_to_end(key)
        while len(self.items) > self.size:
            self.items.popitem(last=False)

    def get(self, key: str) -> Any:
        hit = self.items.get(key)
        if not hit or time.monotonic() - hit[0] > self.ttl:
            return None
        return hit[1]


def _lang(request: Request, cfg) -> str:
    """The browser's first language when the county offers it, else "en"."""
    raw = (request.headers.get("accept-language") or "en").split(",")[0].split(";")[0].strip()
    return county_lang(cfg, raw) if _LANG.match(raw) else "en"


def _image_file(path: Optional[str]) -> Optional[Tuple[Path, str]]:
    if not path:
        return None
    p = Path(path)
    try:
        head = p.read_bytes()[:16] if p.is_file() else b""
    except OSError:
        return None
    kind = sniff(head)
    return (p, kind) if kind in _IMAGE_TYPES else None


def install(app: FastAPI, hub) -> None:  # noqa: C901 - one route table
    cfg = hub.cfg
    pp = hub.pinpoint
    portal_mid = cfg.portal_member()
    # handle -> the redacted image the front-door member returned for it, so a
    # photo checked at pick time can go to whichever town files the report.
    previews = BoundedCache(size=150, ttl=55 * 60)
    # request id -> member, learnt from the merged public list.
    owners: "OrderedDict[str, str]" = OrderedDict()
    seals = {mid: _image_file(m.seal_path) for mid, m in cfg.members.items()}
    hub.heavy_slots = asyncio.Semaphore(HEAVY_SLOTS)
    logo = _image_file(cfg.frontdoor.logo_path)

    def client_ip(request: Request) -> str:
        peer = request.client.host if request.client else None
        return hub.client_ip.resolve(peer, request.headers.get("x-forwarded-for"))

    def remember_owner(srid: str, mid: str) -> None:
        owners[srid.upper()] = mid
        owners.move_to_end(srid.upper())
        while len(owners) > 20000:
            owners.popitem(last=False)

    async def heavy_slot() -> bool:
        """A turn for a body-heavy request (report, photo check); False when none came free."""
        try:
            await asyncio.wait_for(hub.heavy_slots.acquire(), timeout=HEAVY_WAIT)
        except asyncio.TimeoutError:
            log.warning("heavy requests saturated")
            return False
        return True

    def busy() -> JSONResponse:
        return detail(503, "We're handling a lot of reports right now. Try again in a minute.",
                      headers={"Retry-After": "30"})

    def place_public(mid: str) -> Dict[str, Any]:
        m = cfg.members[mid]
        return {"id": mid, "name": m.display_name, "color": m.color,
                "seal_url": f"/brand/seal/{mid}" if seals.get(mid) else None}

    # ------------------------------------------------------------ branding
    @app.get("/brand/seal/{mid}", include_in_schema=False)
    async def seal(mid: str):
        hit = seals.get(mid)
        if not hit:
            return detail(404, "Not found.")
        return FileResponse(hit[0], media_type=hit[1], headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/brand/logo", include_in_schema=False)
    async def brand_logo():
        if not logo:
            return detail(404, "Not found.")
        return FileResponse(logo[0], media_type=logo[1], headers={"Cache-Control": "public, max-age=86400"})

    # ------------------------------------------------------------ settings
    @app.get("/api/system/settings")
    async def settings():
        try:
            src = await pp.portal_json(portal_mid, "/api/system/settings")
        except UpstreamError:
            src = {}
        src = src if isinstance(src, dict) else {}

        def inline(v):
            return v if isinstance(v, str) and v.startswith("data:image/") and len(v) < 2_000_000 else None

        logo_url = "/brand/logo" if logo else inline(src.get("logo_url"))
        out = {
            "id": 0,
            "township_name": cfg.county.name,
            "logo_url": logo_url,
            "favicon_url": logo_url if logo else inline(src.get("favicon_url")),
            "hero_text": src.get("hero_text") if isinstance(src.get("hero_text"), str) else "How can we help?",
            "primary_color": src.get("primary_color") if isinstance(src.get("primary_color"), str) else "#6366f1",
            # Nothing staff-side exists here, and a front-door report is always public.
            "modules": {},
            "social_links": [s for s in (src.get("social_links") or []) if isinstance(s, dict)][:10],
            "privacy_policy": src.get("privacy_policy"),
            "terms_of_service": src.get("terms_of_service"),
            "accessibility_statement": src.get("accessibility_statement"),
            "public_archive_days": src.get("public_archive_days"),
            "updated_at": None,
            "location_first": True,
            "demo_banner": cfg.county.demo_banner,
        }
        return JSONResponse(out, headers={"Cache-Control": "no-cache"})

    @app.get("/api/system/config")
    async def system_config():
        try:
            src = await pp.portal_json(portal_mid, "/api/system/config")
        except UpstreamError:
            src = {}
        enabled = bool(isinstance(src, dict) and src.get("translation_enabled")) and len(cfg.county.languages) > 1
        return {"translation_enabled": enabled, "managed_mode": False}

    # Things the portal reports that have no meaning here: accepted, dropped.
    async def accepted():
        return Response(status_code=204)

    for path in ("/api/system/client-errors", "/api/system/disclaimer/acknowledge", "/api/redirect-ended"):
        app.post(path, include_in_schema=False)(accepted)

    @app.post("/api/feedback/platform")
    async def platform_feedback():
        return {"status": "ok"}

    # Translation of the portal's own text, by the front-door member (whose
    # translator and budget these are; it limits them itself).
    @app.get("/api/system/translate/languages")
    async def translate_languages(request: Request):
        resp = await pp.relay(portal_mid, "GET", "/api/system/translate/languages",
                              client_ip=client_ip(request))
        return _json_relay(resp)

    @app.post("/api/system/translate/batch")
    async def translate_batch(request: Request):
        if not request.headers.get("content-type", "").startswith("application/json"):
            return detail(415, "Send JSON.")
        resp = await pp.relay(portal_mid, "POST", "/api/system/translate/batch", content=await request.body(),
                              content_type="application/json", client_ip=client_ip(request))
        return _json_relay(resp)

    # ------------------------------------------------------------ map
    @app.get("/api/gis/config")
    async def gis_config():
        try:
            src = await pp.portal_json(portal_mid, "/api/gis/config")
        except UpstreamError:
            return detail(502, f"{cfg.members[portal_mid].display_name}'s system didn't respond.")
        if not isinstance(src, dict):
            return detail(502, "Unexpected answer from the town's system.")
        provider = src.get("map_provider")
        if provider and cfg.frontdoor.map_provider and provider != cfg.frontdoor.map_provider:
            log.warning("frontdoor.map_provider does not match the member's map provider; "
                        "the page's CSP will block its map", extra={"member": portal_mid})
        out = {k: src.get(k) for k in (
            "has_google_maps", "google_maps_api_key", "google_maps_map_id", "map_provider",
            "geocode_provider", "map_credentials", "map_provider_missing", "township_boundary",
            "default_center", "default_zoom")}
        if not out.get("default_center"):
            out["default_center"] = {"lat": cfg.county.center[0], "lng": cfg.county.center[1]}
            out["default_zoom"] = cfg.county.zoom
        out["region_outlines"] = hub.region_outlines
        return JSONResponse(out, headers={"Cache-Control": "no-store"})

    @app.get("/api/map-layers/")
    async def map_layers():
        return []

    # ------------------------------------------------------------ where
    async def spot_lists(sp: Spot, lang: str) -> Tuple[Dict[str, List[dict]], Optional[str]]:
        """Each relevant member's categories; the second value names a member that failed."""
        mids = members_for(cfg, sp)
        got = await asyncio.gather(*(pp.portal_services(m, lang) for m in mids), return_exceptions=True)
        lists, failed = {}, None
        for m, g in zip(mids, got):
            if isinstance(g, Exception):
                failed = failed or m
                lists[m] = []
            else:
                lists[m] = g
        return lists, failed

    @app.get("/api/resolve-location")
    async def resolve_location(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180)):
        sp = locate(cfg, hub.geo, lat, lng)
        out: Dict[str, Any] = {"status": sp.status, "place": None, "notice": None,
                               "key": f"{sp.status}:{sp.municipality or ''}"}
        if sp.status == "member":
            out["place"] = place_public(sp.town)
        elif sp.status == "non_member":
            nm = cfg.non_members.get(sp.municipality)
            name = nm.display_name if nm else sp.municipality
            out["place"] = {"id": None, "name": name, "color": None, "seal_url": None}
            contacts = []
            if nm:
                if nm.phone or nm.website or nm.email:
                    contacts.append({"name": name, "phone": nm.phone, "email": nm.email, "url": nm.website})
                if nm.tool_url:
                    contacts.append({"name": nm.tool_name or "Online requests", "url": nm.tool_url})
            out["notice"] = {
                "jurisdiction": name,
                "message": (nm.note if nm and nm.note else
                            f"{name} isn't part of this service yet. For town services, contact {name} directly."),
                "message_is_default": not (nm and nm.note),
                "contacts": contacts,
            }
        return out

    @app.get("/api/services/")
    async def services(request: Request, lat: Optional[float] = Query(None, ge=-90, le=90),
                       lng: Optional[float] = Query(None, ge=-180, le=180)):
        # Without a spot there is no one list to show: the page asks where first.
        if lat is None or lng is None:
            return []
        sp = locate(cfg, hub.geo, lat, lng)
        if sp.status == "outside":
            return []
        lists, failed = await spot_lists(sp, _lang(request, cfg))
        if failed and failed == sp.town:
            return detail(502, f"{cfg.members[failed].display_name}'s system didn't respond. Try again shortly.")
        tiles = merge(cfg, sp, lists)
        return [portal_service(i, mid, s) for i, (mid, s) in enumerate(tiles)]

    def portal_service(i: int, mid: str, s: Dict[str, Any]) -> Dict[str, Any]:
        rc = s.get("routing_config") if isinstance(s.get("routing_config"), dict) else {}
        mode = s.get("routing_mode") or "township"
        out_rc: Dict[str, Any] = {}
        if isinstance(rc.get("custom_questions"), list):
            out_rc["custom_questions"] = rc["custom_questions"]
        named = None
        if mode == "third_party":
            first = (rc.get("contacts") or [{}])[0] if isinstance(rc.get("contacts"), list) else {}
            named = cfg.member_for_name(rc.get("third_party_name") or (first or {}).get("name"))
        if mode == "third_party" and not (named and named != mid):
            # Handled outside the service altogether: shown as the town shows it.
            routing_mode = "third_party"
            for k in ("message", "third_party_name", "contacts"):
                if k in rc:
                    out_rc[k] = rc[k]
        else:
            # Every other category is checked against the spot when it is
            # picked, so a state highway is caught before anyone types.
            routing_mode = "road_based"
        return {
            "id": i + 1,
            "service_code": s["service_code"],
            "service_name": s.get("service_name") or s["service_code"],
            "description": s.get("description"),
            "icon": s.get("icon") or "HelpCircle",
            "is_active": True,
            "display_order": i,
            "sla_hours": None,
            # Every report here starts from a spot, which is how it is routed.
            "location_mode": "required",
            "hidden_from_public": bool(s.get("hidden_from_public")),
            "departments": [],
            "routing_mode": routing_mode,
            "routing_config": out_rc,
        }

    async def make_plan(code: str, lat: float, lng: float, ip: str):
        sp = locate(cfg, hub.geo, lat, lng)
        if sp.status == "outside":
            return sp, None, None
        lists, _ = await spot_lists(sp, "en")
        tiles = merge(cfg, sp, lists)
        tile = next(((m, s) for m, s in tiles if s["service_code"] == code), None)
        if tile is None:
            return sp, None, None
        mid, svc = tile
        town_answer = await pp.road_check(mid, code, lat, lng, client_ip=ip)
        codes_of: Dict[str, List[str]] = {m: [s["service_code"] for s in lst] for m, lst in lists.items()}
        # A town rule may name a member whose list was not needed for the spot.
        if town_answer and town_answer.get("blocked"):
            named = cfg.member_for_name(town_answer.get("jurisdiction"))
            if named and named not in codes_of:
                try:
                    codes_of[named] = [s["service_code"] for s in await pp.portal_services(named, "en")]
                except UpstreamError:
                    codes_of[named] = []
        p = plan(cfg, hub.geo, sp, tiles, code, lat, lng, town_answer, codes_of)
        return sp, p, town_answer

    def detected(sp: Spot, town_answer: Optional[dict]) -> Optional[Dict[str, Any]]:
        d = (town_answer or {}).get("detected_road")
        if isinstance(d, dict) and d.get("name"):
            try:
                return {"name": str(d["name"])[:200], "distance_m": float(d.get("distance_m") or 0)}
            except (TypeError, ValueError):
                pass
        if sp.road_name:
            return {"name": sp.road_name, "distance_m": sp.road_distance_m or 0.0}
        return None

    @app.post("/api/road-check")
    async def road_check(body: RoadCheckIn, request: Request):
        clear = {"blocked": False, "block_type": None, "jurisdiction": None, "message": "",
                 "message_is_default": False, "contacts": [], "road": None, "detected_road": None}
        if body.lat is None or body.long is None:
            return clear
        sp, p, town_answer = await make_plan(body.service_code, body.lat, body.long, client_ip(request))
        out = {**clear, "detected_road": detected(sp, town_answer)}
        if p is not None and p.action == "redirect":
            out.update({"blocked": True, **p.redirect})
        return out

    # ------------------------------------------------------------ submit
    @app.post(PORTAL_SUBMIT)
    async def submit(request: Request):
        # The slot is taken before the body is read, so waiting reports hold
        # a connection, not their photos.
        if not await heavy_slot():
            return busy()
        try:
            return await submit_report(request)
        finally:
            hub.heavy_slots.release()

    async def submit_report(request: Request):
        try:
            raw = await request.json()
            body = PortalCreateIn.model_validate(raw)
        except ValidationError as exc:
            fields = [".".join(str(p) for p in e.get("loc", ())) or "request" for e in exc.errors()]
            return detail(422, [{"msg": f"Please check: {', '.join(sorted(set(fields))[:5])}."}])
        except ValueError:
            return detail(400, "The request body is not valid JSON.")
        if body.lat is None or body.long is None:
            return detail(400, "Choose the spot on the map first.")
        lang = (body.preferred_language or "en").lower()
        if not _LANG.match(lang):
            lang = "en"

        sp, p, _ = await make_plan(body.service_code, body.lat, body.long, client_ip(request))
        if sp.status == "outside":
            return detail(400, f"That location is outside {cfg.county.name}.")
        if p is None or p.action == "none":
            return detail(409, {"error": "category_moved",
                                "message": "That problem isn't offered at this spot. Choose it again."})
        if p.action == "redirect":
            r = p.redirect
            return detail(409, {"error": "redirected", "jurisdiction": r.get("jurisdiction"),
                                "message": r.get("message") or "This is handled by another agency.",
                                "contacts": r.get("contacts"), "road": r.get("road")})
        target = p.member

        # Photos: a pick-time handle works only at the member that checked it
        # (the front door's own member). For any other town the redacted copy
        # that check returned goes instead; without one, the browser is asked
        # to resend the photo itself (the portal does that on this 409).
        media, stale = [], []
        for item in body.media_urls:
            if item.startswith(HANDLE_PREFIX):
                if target == portal_mid:
                    media.append(item)
                else:
                    prev = previews.get(item)
                    (media.append(prev) if prev else stale.append(item))
            elif item.startswith("data:image/"):
                media.append(item)
            else:
                return detail(400, "Photos must be attached from this page.")
        if stale:
            return detail(409, {"error": "stale_photo_handles", "handles": stale,
                                "message": "Your photos took too long to attach. Submit again."})
        try:
            inline = validate_photos([m for m in media if not m.startswith(HANDLE_PREFIX)],
                                     max_bytes=PORTAL_PHOTO_BYTES)
        except MediaError as exc:
            return detail(400, str(exc))
        it = iter(inline)
        media = [m if m.startswith(HANDLE_PREFIX) else next(it) for m in media]

        # Custom answers travel keyed by question label; the GeoReport route
        # wants attribute[<question id>]. Answers to questions the filing
        # member does not ask (the report moved to another member) are kept
        # in the description rather than dropped.
        questions: Dict[str, str] = {}
        try:
            for s in await pp.portal_services(target, "en"):
                if s.get("service_code") == p.service_code:
                    for q in ((s.get("routing_config") or {}).get("custom_questions") or []):
                        if isinstance(q, dict) and q.get("label") and q.get("id") is not None:
                            questions[str(q["label"])] = str(q["id"])
        except UpstreamError:
            return detail(502, f"{cfg.members[target].display_name}'s system didn't respond. "
                               "Your report wasn't sent.")
        attributes: Dict[str, Union[str, List[str]]] = {}
        leftovers = []
        for label, value in body.custom_fields.items():
            vals = value if isinstance(value, list) else [value]
            vals = [v for v in vals if v.strip()]
            if not vals:
                continue
            if label in questions:
                attributes[questions[label]] = vals if isinstance(value, list) else vals[0]
            else:
                leftovers.append(f"{label}: {', '.join(vals)}")
        description = body.description
        if leftovers:
            description = (description + "\n\n" + "\n".join(leftovers))[:4000]

        payload: Dict[str, Any] = {"service_code": p.service_code, "lat": body.lat, "long": body.long,
                                   "description": description, "preferred_language": lang}
        for k, v in (("address_string", body.address), ("first_name", body.first_name),
                     ("last_name", body.last_name), ("email", str(body.email) if body.email else None),
                     ("phone", body.phone)):
            if v:
                payload[k] = v
        if media:
            payload["media_url"] = media
        if attributes:
            payload["attribute"] = attributes

        res = await pp.submit(target, payload)
        m = cfg.members[target]
        outcome = res["outcome"]
        if outcome == "filed":
            srid = res["service_request_id"]
            try:
                hub.index.add(srid, target)
            except Exception:
                log.exception("index write failed", extra={"member": target})
            remember_owner(srid, target)
            log.info("report filed", extra={"member": target, "reason": p.reason})
            held = 0
            notice = res.get("service_notice") or ""
            mt = re.match(r"^(\d+) photo", notice)
            if mt:
                held = int(mt.group(1))
            now = datetime.now(timezone.utc).isoformat()
            return JSONResponse({
                "service_request_id": srid, "service_code": p.service_code, "status": "open",
                "description": body.description, "requested_datetime": now, "updated_datetime": now,
                "photos_pending_review": held,
                "handled_by": {"id": target, "name": m.display_name},
            }, status_code=201)
        if outcome == "redirected":
            return detail(409, {"error": "redirected", "jurisdiction": res.get("jurisdiction"),
                                "message": res.get("message") or "This is handled by another agency.",
                                "contacts": res.get("contacts") or [], "road": res.get("road")})
        if outcome == "rejected":
            return detail(400, " ".join(res.get("messages") or []) or "The report wasn't accepted.")
        if outcome == "busy":
            return detail(503, f"{m.display_name}'s system is busy. Try again in a minute.",
                          headers={"Retry-After": "60"})
        if outcome == "config_error":
            return detail(502, f"We couldn't send this to {m.display_name}. Your report wasn't sent.")
        return detail(504, f"{m.display_name}'s system didn't respond. "
                           + ("Your report may have been filed; check before sending it again."
                              if res.get("maybe_filed") else "Your report wasn't sent."))

    # ------------------------------------------------------------ photos
    @app.post("/api/open311/v2/photos/screen")
    async def photo_screen(request: Request):
        if not request.headers.get("content-type", "").startswith("multipart/form-data"):
            return detail(415, "Send the photo as a file upload.")
        if not await heavy_slot():
            return busy()
        try:
            return await screen_photo(request)
        finally:
            hub.heavy_slots.release()

    async def screen_photo(request: Request):
        resp = await pp.relay(portal_mid, "POST", "/api/open311/v2/photos/screen", content=await request.body(),
                              content_type=request.headers.get("content-type"), client_ip=client_ip(request),
                              timeout=30.0)
        out = _json_relay(resp)
        if resp is not None and resp.status_code == 200:
            data = _json(resp)
            if isinstance(data, dict) and isinstance(data.get("handle"), str) \
                    and data.get("status") == "ready" and isinstance(data.get("preview"), str) \
                    and data["preview"].startswith("data:image/"):
                previews.put(data["handle"], data["preview"])
        return out

    # ------------------------------------------------------------ tracker
    def csv(value: Optional[str]) -> set:
        return {v.strip() for v in (value or "").split(",") if v.strip()}

    @app.get("/api/open311/v2/public/requests")
    async def public_requests(status: Optional[str] = Query(None, max_length=100),
                              service_code: Optional[str] = Query(None, max_length=500)):
        # Each town's whole list is fetched (one cached entry per town) and
        # filtered here, as the town would (comma-delimited, any of).
        statuses, codes = csv(status), csv(service_code)
        mids = list(cfg.members)
        shares = await asyncio.gather(*(pp.shared_requests(m) for m in mids))
        # Only a town that has said yes is listed: not sharing, a refused or
        # missing key, or no answer at all leaves it out.
        mids = [m for m, s in zip(mids, shares) if s.get("state") == "ok"]
        lists = await asyncio.gather(*(pp.public_requests(m) for m in mids))
        rows: List[Dict[str, Any]] = []
        for m, lst in zip(mids, lists):
            for r in lst or []:
                remember_owner(str(r["service_request_id"]), m)
                if statuses and r.get("status") not in statuses:
                    continue
                if codes and r.get("service_code") not in codes:
                    continue
                # Which town has it, for the tracker's town filter.
                rows.append({**r, "agency_name": cfg.members[m].display_name})
        rows.sort(key=lambda r: str(r.get("requested_datetime") or ""), reverse=True)
        return JSONResponse(rows, headers={"Cache-Control": "no-cache"})

    async def owner_of(srid: str) -> Optional[str]:
        mid = owners.get(srid.upper())
        if mid in cfg.members:
            return mid
        hit = hub.index.find(srid)
        if hit and hit[0] in cfg.members:
            return hit[0]
        mid = await pp.probe_owner(srid)
        if mid is not None:
            remember_owner(srid, mid)
        return mid

    async def relay_public(request: Request, srid: str, suffix: str, method: str = "GET",
                           content: Optional[bytes] = None):
        if not _SRID.match(srid):
            return detail(404, "Request not found")
        mid = await owner_of(srid)
        if mid is None:
            return detail(404, "Request not found")
        from urllib.parse import quote
        resp = await pp.relay(mid, method, f"/api/open311/v2/public/requests/{quote(srid, safe='')}{suffix}",
                              content=content, content_type="application/json" if content else None,
                              client_ip=client_ip(request))
        return _json_relay(resp)

    @app.get("/api/open311/v2/public/requests/{srid}")
    async def public_detail(srid: str, request: Request):
        return await relay_public(request, srid, "")

    @app.get("/api/open311/v2/public/requests/{srid}/comments")
    async def public_comments(srid: str, request: Request):
        return await relay_public(request, srid, "/comments")

    @app.post("/api/open311/v2/public/requests/{srid}/comments")
    async def public_comment_add(srid: str, body: CommentIn, request: Request):
        import json as _j
        return await relay_public(request, srid, "/comments", method="POST",
                                  content=_j.dumps({"content": body.content}).encode())

    @app.get("/api/open311/v2/public/requests/{srid}/audit-log")
    async def public_audit(srid: str, request: Request):
        return await relay_public(request, srid, "/audit-log")


def _json_relay(resp) -> Response:
    if resp is None:
        return detail(502, "The town's system didn't respond.")
    if not resp.headers.get("content-type", "").startswith("application/json"):
        if resp.status_code == 204:
            return Response(status_code=204)
        return detail(502, "Unexpected answer from the town's system.")
    return Response(resp.content, status_code=resp.status_code, media_type="application/json",
                     headers={"Cache-Control": "no-store"})


def region_outlines(cfg, geo) -> List[Dict[str, Any]]:
    """Each participating town's outline, in its colour, for the location map."""
    fc = geo.outlines_geojson({})
    by_name = {f["properties"]["name"]: f for f in fc["features"]}
    out = []
    for mid, m in cfg.members.items():
        f = by_name.get(m.municipality or "")
        if f:
            out.append({"id": mid, "name": m.display_name, "color": m.color,
                        "geojson": {"type": "Feature", "properties": {"name": m.display_name},
                                    "geometry": f["geometry"]}})
    return out


def inline_script_hashes(index_html: str) -> List[str]:
    """CSP hashes for the built page's inline <script>s (the service-worker
    registration), so they run without allowing inline script in general.
    JSON-LD blocks are data, not script, and need none."""
    import base64
    out = []
    for m in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<body>.*?)</script>", index_html, re.S | re.I):
        attrs = m.group("attrs")
        if "src=" in attrs or "application/ld+json" in attrs:
            continue
        digest = hashlib.sha256(m.group("body").encode()).digest()
        out.append("'sha256-" + base64.b64encode(digest).decode() + "'")
    return out
