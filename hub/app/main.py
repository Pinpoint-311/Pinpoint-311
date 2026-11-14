"""Regional 311 front door: one county-wide site, each report filed with the town that owns it."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .config import HubConfig, load_config, read_api_keys
from .geo import GeoIndex
from .geocode import GeocodeError, Geocoder
from .logs import setup_logging
from .media import MediaError, validate_photos
from .pinpoint import Pinpoint, UpstreamError
from . import portal_api
from .ratelimit import ClientIP, SlidingWindow, bucket_for
from .routing import Decision, allowed_members, decide, member_public, resolve
from .store import RequestIndex

log = logging.getLogger("hub")

HUB_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = HUB_DIR / "static"  # favicon only
# The normal portal build (frontend/dist: index.html, assets/, ...); see the Dockerfile.
WEB_DIR = Path(os.environ.get("HUB_WEB_DIR") or HUB_DIR / "web")
SUBMIT_BODY_MAX = 10 * 1024 * 1024
PHOTO_BODY_MAX = 13 * 1024 * 1024  # the town's screen takes photos up to 12 MB
OTHER_BODY_MAX = 64 * 1024

# What each map vendor's SDK loads, as the town portal's own policy (Caddyfile)
# admits it. Only the vendor named in frontdoor.map_provider is let in.
MAP_CSP: Dict[str, Dict[str, str]] = {
    "google": {
        "script": "https://maps.googleapis.com https://*.gstatic.com",
        "style": "https://fonts.googleapis.com",
        "font": "https://fonts.gstatic.com",
        "img": "https://*.googleapis.com https://*.gstatic.com https://*.google.com https://*.ggpht.com",
        "connect": "https://maps.googleapis.com https://places.googleapis.com https://*.googleapis.com "
                   "https://*.gstatic.com",
        "worker": "blob:",
    },
    "esri": {
        "script": "https://js.arcgis.com",
        "style": "https://js.arcgis.com",
        "font": "https://js.arcgis.com",
        "img": "https://js.arcgis.com https://*.arcgis.com https://*.arcgisonline.com",
        # blob:/data: too: the SDK fetches its own generated sprites and workers.
        "connect": "https://js.arcgis.com https://*.arcgis.com https://*.arcgisonline.com blob: data:",
        "worker": "'self' blob: https://js.arcgis.com",
    },
    "azure": {
        "script": "https://atlas.microsoft.com",
        "style": "https://atlas.microsoft.com",
        "font": "https://atlas.microsoft.com",
        "img": "https://atlas.microsoft.com https://*.atlas.microsoft.com",
        "connect": "https://atlas.microsoft.com https://*.atlas.microsoft.com blob: data:",
        "worker": "'self' blob: https://atlas.microsoft.com",
    },
    "apple": {
        "script": "https://cdn.apple-mapkit.com",
        "style": "",
        "font": "",
        "img": "https://cdn.apple-mapkit.com https://*.apple-mapkit.com",
        "connect": "https://cdn.apple-mapkit.com https://*.apple-mapkit.com",
        "worker": "blob:",
    },
}


def build_csp(map_provider: Optional[str], script_hashes: Optional[List[str]] = None) -> str:
    """Self only, plus one map vendor when the page has a map.

    With a map: the vendor's hosts, 'unsafe-eval' (the SDKs need it; the town
    portal grants it for the same reason), and inline styles (the SDKs inject
    <style> and the shared map popups set style attributes). Never inline
    script: the page has none.
    """
    v = MAP_CSP.get(map_provider or "")

    def src(*parts: str) -> str:
        return " ".join(p for p in parts if p)

    return "; ".join([
        "default-src 'self'",
        src("script-src 'self'", *(script_hashes or []), v and "'unsafe-eval'", v and v["script"]),
        src("style-src 'self'", v and "'unsafe-inline'", v and v["style"]),
        src("img-src 'self' data: blob:", v and v["img"]),
        src("connect-src 'self'", v and v["connect"]),
        src("font-src 'self'", v and v["font"]),
        # 'self' for the portal's own service worker (/sw.js).
        src("worker-src 'self'", v["worker"].replace("'self'", "").strip() if v else ""),
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "manifest-src 'self'",
    ])


PHOTO_SCREEN = "/api/open311/v2/photos/screen"
_SRID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$")


# --------------------------------------------------------------------------- models
class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RouteIn(_In):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    member: str = Field(min_length=1, max_length=41)
    service_code: str = Field(min_length=1, max_length=50)


class SubmitIn(RouteIn):
    # The category the resident picked. The hub re-runs the road rules itself
    # and files with the final owner; target_* is what the browser was shown,
    # so a disagreement is caught instead of filed somewhere unexpected.
    target_member: Optional[str] = Field(None, max_length=41)
    target_service_code: Optional[str] = Field(None, max_length=50)
    description: str = Field(min_length=10, max_length=4000)
    attributes: Dict[str, Union[str, List[str]]] = Field(default_factory=dict)
    photos: List[str] = Field(default_factory=list, max_length=10)
    first_name: Optional[str] = Field(None, max_length=100)
    last_name: Optional[str] = Field(None, max_length=100)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(None, max_length=40, pattern=r"^[0-9+()\-.\s xX]*$")
    address: Optional[str] = Field(None, max_length=500)
    language: str = Field("en", pattern=r"^[a-z]{2}(-[A-Za-z]{2})?$")

    @field_validator("email", "first_name", "last_name", "phone", "address", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("attributes")
    @classmethod
    def _attr_bounds(cls, v):
        if len(v) > 50:
            raise ValueError("too many answers")
        for k, val in v.items():
            if len(k) > 100:
                raise ValueError("answer code too long")
            vals = val if isinstance(val, list) else [val]
            if len(vals) > 50 or any(len(x) > 1000 for x in vals):
                raise ValueError("answer too long")
        return v


def _err(status: int, error: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": error, "message": message, **extra}, status_code=status)


# --------------------------------------------------------------------------- middleware
class Guard:
    """Security headers, body caps, rate limits and a PII-free access log, as raw ASGI."""

    def __init__(self, app, hub: "Hub"):
        self.app = app
        self.hub = hub

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = time.monotonic()
        path = scope.get("path", "")
        method = scope.get("method", "GET")
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        peer = (scope.get("client") or (None,))[0]
        ip = self.hub.client_ip.resolve(peer, headers.get("x-forwarded-for"))
        status_holder = {"status": 0, "started": False, "too_large": False, "replaced": False}
        extra_headers = self.hub.security_headers

        async def send_raw(message):
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                status_holder["started"] = True
                hdrs = [(k, v) for k, v in message.get("headers", [])
                        if k.lower() not in {h for h, _ in extra_headers}]
                message = {**message, "headers": hdrs + list(extra_headers)}
            await send(message)

        async def respond(resp: Response):
            await resp(scope, receive, send_raw)

        async def send_wrapped(message):
            # The body went over the cap mid-stream: whatever the app made of
            # the truncated body is replaced by a 413.
            if status_holder["too_large"]:
                if not status_holder["replaced"] and not status_holder["started"]:
                    status_holder["replaced"] = True
                    await respond(_err(413, "too_large", "That request is too large."))
                return
            await send_raw(message)

        try:
            bucket = bucket_for(method, path)
            if bucket:
                wait = self.hub.limiter.check(bucket, ip)
                if wait is not None:
                    return await respond(JSONResponse(
                        {"error": "rate_limited", "message": "Too many requests. Please wait a moment and try again.",
                         "retry_after": wait}, status_code=429, headers={"Retry-After": str(wait)}))

            cap = (SUBMIT_BODY_MAX if path == "/api/submit" else
                   portal_api.PORTAL_SUBMIT_MAX if path == portal_api.PORTAL_SUBMIT else
                   PHOTO_BODY_MAX if path == PHOTO_SCREEN else OTHER_BODY_MAX)
            declared = headers.get("content-length")
            if declared is not None:
                try:
                    if int(declared) > cap:
                        return await respond(_err(413, "too_large", "That request is too large."))
                except ValueError:
                    return await respond(_err(400, "bad_request", "Bad Content-Length."))
            seen = 0

            async def receive_capped():
                nonlocal seen
                # Over the cap: tell the app the client went away, so the body
                # is never parsed (a truncated body must not reach a handler).
                if status_holder["too_large"]:
                    return {"type": "http.disconnect"}
                message = await receive()
                if message["type"] == "http.request":
                    seen += len(message.get("body", b""))
                    if seen > cap:
                        status_holder["too_large"] = True
                        return {"type": "http.disconnect"}
                return message

            try:
                await self.app(scope, receive_capped, send_wrapped)
            except Exception:
                if not status_holder["too_large"]:
                    raise
            if status_holder["too_large"] and not status_holder["replaced"] and not status_holder["started"]:
                status_holder["replaced"] = True
                await respond(_err(413, "too_large", "That request is too large."))
        finally:
            if path != "/health":
                log.info("request", extra={
                    "method": method, "path": path if path.startswith(("/api/", "/static/", "/assets/")) or path in (
                        "/", "/find", "/county", "/privacy", "/terms", "/accessibility") else "(other)",
                    "status": status_holder["status"],
                    "ms": int((time.monotonic() - started) * 1000)})


# --------------------------------------------------------------------------- app state
class Hub:
    def __init__(self, cfg: HubConfig, keys: Dict[str, Optional[str]], db_path: str,
                 transport: Optional[httpx.AsyncBaseTransport] = None,
                 geocode_transport: Optional[httpx.AsyncBaseTransport] = None,
                 geo: Optional[GeoIndex] = None, script_hashes: Optional[List[str]] = None):
        self.cfg = cfg
        self.geo = geo or GeoIndex.from_files(
            cfg.geodata.municipalities_path, cfg.geodata.municipality_name_property,
            cfg.geodata.roads_path, cfg.geodata.road_owner_property, cfg.geodata.road_name_property)
        self.pinpoint = Pinpoint(cfg, keys, transport=transport)
        self.geocoder = Geocoder(cfg, transport=geocode_transport)
        self.index = RequestIndex(db_path)
        self.limiter = SlidingWindow()
        self.client_ip = ClientIP(cfg.proxy_trusted_cidrs)
        hdrs = [
            ("content-security-policy", build_csp(cfg.frontdoor.map_provider, script_hashes)),
            ("x-content-type-options", "nosniff"),
            ("referrer-policy", "strict-origin-when-cross-origin"),
            ("permissions-policy", "geolocation=(self), camera=(), microphone=(), payment=(), usb=()"),
            ("x-frame-options", "DENY"),
            ("cross-origin-opener-policy", "same-origin"),
        ]
        if cfg.noindex:
            hdrs.append(("x-robots-tag", "noindex, nofollow"))
        self.security_headers = [(k.encode(), v.encode()) for k, v in hdrs]
        self.outlines = json.dumps(self.geo.outlines_geojson(self._muni_status()), separators=(",", ":"))
        self.public_config = self._public_config()
        self.region_outlines = portal_api.region_outlines(cfg, self.geo)
        missing = [mid for mid, k in keys.items() if not k]
        for mid in missing:
            log.warning("api key env var not set", extra={"member": mid, "env": cfg.members[mid].api_key_env})
        geo_names = set(self.geo.names)
        for mid, m in cfg.members.items():
            if m.municipality and m.municipality not in geo_names:
                log.warning("member municipality not in geodata", extra={"member": mid})
        for name in cfg.non_members:
            if name not in geo_names:
                log.warning("non-member municipality not in geodata", extra={"municipality": name})

    def _muni_status(self) -> Dict[str, Dict[str, Any]]:
        out = {}
        for name in self.geo.names:
            mid = self.cfg.member_for_municipality(name)
            if mid:
                m = self.cfg.members[mid]
                out[name] = {"status": "member", "member": mid, "display_name": m.display_name, "color": m.color}
            else:
                nm = self.cfg.non_members.get(name)
                out[name] = {"status": "non_member", "display_name": nm.display_name if nm else name}
        return out

    def _public_config(self) -> Dict[str, Any]:
        c = self.cfg
        return {
            "county": c.county.model_dump(),
            "members": [{**member_public(c, mid), "municipality": m.municipality}
                        for mid, m in c.members.items()],
            "non_members": [{"municipality": name, **nm.model_dump()} for name, nm in c.non_members.items()],
            "agencies": [{"id": aid, **a.model_dump()} for aid, a in c.agencies.items()],
            "strings": c.strings,
            "overview_days": c.overview_days,
            "limits": {"description_min": 10, "description_max": 4000, "photos_max": 3,
                       "photo_bytes_max": int(2.5 * 1024 * 1024)},
        }

    def track_url(self, mid: str, srid: str) -> str:
        return f"{self.cfg.members[mid].public_url}/#track/{quote(srid, safe='')}"

    def check_point(self, lat: float, lng: float) -> Optional[JSONResponse]:
        if not self.cfg.county.contains(lat, lng):
            return _err(400, "out_of_area", f"That location is outside {self.cfg.county.name}.")
        return None

    async def final_route(self, body: RouteIn):
        """(decision, service definition) for a pick, or a JSONResponse to return."""
        bad = self.check_point(body.lat, body.lng)
        if bad:
            return bad
        if body.member not in self.cfg.members:
            return _err(400, "unknown_member", "Unknown service provider.")
        allowed = allowed_members(self.cfg, self.geo, body.lat, body.lng)
        if body.member not in allowed:
            return _err(400, "not_here", "That service provider does not cover this location.")
        try:
            picked = await self.pinpoint.service(body.member, body.service_code)
        except UpstreamError:
            return self.unavailable(body.member)
        if picked is None:
            return _err(400, "unknown_category", "That category is not available. Please pick another.")
        d = decide(self.cfg, self.geo, body.member, body.service_code, body.lat, body.lng)
        if d.action != "file":
            return d, None
        if d.member == body.member:
            return d, picked
        try:
            target = await self.pinpoint.service(d.member, d.service_code)
        except UpstreamError:
            return self.unavailable(d.member)
        if target is None:
            # A category_map pointing at a code the owner does not have is a
            # config mistake; keep the report with the town rather than lose it.
            log.error("road owner category missing", extra={"member": d.member, "code": d.service_code})
            return Decision(action="file", member=body.member, service_code=body.service_code,
                            from_member=body.member), picked
        return d, target

    def unavailable(self, mid: str) -> JSONResponse:
        m = self.cfg.members[mid]
        return _err(502, "unavailable", f"{m.display_name}'s system didn't respond.",
                    member=member_public(self.cfg, mid))

    async def aclose(self):
        await self.pinpoint.aclose()
        await self.geocoder.aclose()
        self.index.close()


# --------------------------------------------------------------------------- validation
def check_answers(service: Dict[str, Any], answers: Dict[str, Union[str, List[str]]]):
    """Answers as Pinpoint wants them ({code: str | [str]}), or a list of problems."""
    defs = {a["code"]: a for a in service.get("attributes") or []}
    problems: List[Dict[str, str]] = []
    out: Dict[str, Union[str, List[str]]] = {}
    for code in answers:
        if code not in defs:
            problems.append({"field": f"attribute:{code}", "message": "This question is not part of the category."})
    for code, a in defs.items():
        raw = answers.get(code)
        vals = [v.strip() for v in (raw if isinstance(raw, list) else [raw]) if isinstance(v, str) and v.strip()]
        if not vals:
            if a["required"]:
                problems.append({"field": f"attribute:{code}", "message": f"{a['label']} is required."})
            continue
        keys = {v["key"] for v in a.get("values") or []}
        dt = a["datatype"]
        if dt == "multivaluelist":
            if any(v not in keys for v in vals):
                problems.append({"field": f"attribute:{code}", "message": f"{a['label']}: pick from the list."})
                continue
            out[code] = vals
            continue
        if len(vals) > 1:
            problems.append({"field": f"attribute:{code}", "message": f"{a['label']}: one answer only."})
            continue
        v = vals[0]
        if dt == "singlevaluelist" and v not in keys:
            problems.append({"field": f"attribute:{code}", "message": f"{a['label']}: pick from the list."})
            continue
        if dt == "number":
            try:
                n = float(v)
                if n != n or n in (float("inf"), float("-inf")):
                    raise ValueError
            except ValueError:
                problems.append({"field": f"attribute:{code}", "message": f"{a['label']} must be a number."})
                continue
        if dt == "datetime":
            try:
                datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                problems.append({"field": f"attribute:{code}", "message": f"{a['label']} must be a date."})
                continue
        out[code] = v
    return out, problems


def _parse_day(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _parse_ts(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _s(value: Any, n: int = 200) -> Optional[str]:
    if value is None or value == "":
        return None
    return str(value)[:n]


def _f(value: Any) -> Optional[float]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) <= 180 else None


_STATUSES = {"open", "in_progress", "closed"}


def _local(request: Request) -> bool:
    host = request.client.host if request.client else ""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
    return loopback and "x-forwarded-for" not in request.headers


# --------------------------------------------------------------------------- app
def create_app(cfg: Optional[HubConfig] = None, *, keys: Optional[Dict[str, Optional[str]]] = None,
               db_path: Optional[str] = None, transport: Optional[httpx.AsyncBaseTransport] = None,
               geocode_transport: Optional[httpx.AsyncBaseTransport] = None,
               geo: Optional[GeoIndex] = None, web_dir: Optional[Path] = None) -> FastAPI:
    setup_logging()
    web_dir = Path(web_dir or WEB_DIR)
    index_file = web_dir / "index.html"
    if not index_file.is_file():
        log.error("portal not built", extra={"dir": str(web_dir)})
    cfg = cfg or load_config()
    keys = read_api_keys(cfg) if keys is None else keys
    db_path = db_path or os.environ.get("HUB_DB_PATH", "/data/hub.sqlite3")
    hashes = portal_api.inline_script_hashes(index_file.read_text(encoding="utf-8")) if index_file.is_file() else []
    hub = Hub(cfg, keys, db_path, transport=transport, geocode_transport=geocode_transport, geo=geo,
              script_hashes=hashes)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        await hub.aclose()

    app = FastAPI(title="Regional 311", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.hub = hub

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError):
        # Name the fields, never echo their values.
        fields = []
        for e in exc.errors():
            loc = [str(p) for p in e.get("loc", ()) if p not in ("body", "query", "path")]
            fields.append({"field": ".".join(loc) or "request", "message": e.get("msg", "invalid")})
        return JSONResponse({"error": "invalid", "message": "Please check the highlighted fields.",
                             "fields": fields[:20]}, status_code=422)

    # ---- pages: the normal portal build. Only the resident side exists here;
    # /staff, /admin, /login and the rest are 404s like any unknown path.
    async def page():
        if not index_file.is_file():
            return PlainTextResponse("This site is not built yet.", status_code=503)
        return FileResponse(index_file, media_type="text/html", headers={"Cache-Control": "no-cache"})

    for route in ("/", "/privacy", "/terms", "/accessibility"):
        app.get(route, include_in_schema=False)(page)

    # The county overview and "find my request" are the portal's own tracker
    # now: every sharing town's requests, searchable, each opening in place.
    async def to_tracker():
        return RedirectResponse("/#track", status_code=302)

    for route in ("/county", "/find"):
        app.get(route, include_in_schema=False)(to_tracker)
    app.mount("/assets", StaticFiles(directory=web_dir / "assets", check_dir=False), name="assets")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/robots.txt", include_in_schema=False)
    async def robots():
        body = "User-agent: *\nDisallow: /\n" if cfg.noindex else "User-agent: *\nDisallow: /api/\n"
        return PlainTextResponse(body)

    # ---- health
    probe = {"task": None, "at": 0.0}

    @app.get("/health")
    async def health(request: Request):
        # Reachability is what the hub last saw. When that is older than five
        # minutes a background probe refreshes it; the health check itself
        # never waits on a town (Docker calls it every 30 s).
        if (probe["task"] is None or probe["task"].done()) and time.monotonic() - probe["at"] > 300:
            probe["at"] = time.monotonic()
            probe["task"] = asyncio.create_task(hub.pinpoint.probe_all())
        # Per-town detail only from inside the container (Docker's own check,
        # an operator's `docker exec`): loopback, and not relayed by the proxy,
        # which always adds X-Forwarded-For. Everyone else sees the status alone.
        if not _local(request):
            return {"status": "ok"}
        members = {}
        for mid in cfg.members:
            when, state = hub.pinpoint.health.get(mid, (None, "unknown"))
            members[mid] = {"state": state, "checked": when, "key_configured": bool(keys.get(mid))}
        return {"status": "ok", "members": members}

    # ---- config + map data
    @app.get("/api/config")
    async def public_config():
        return JSONResponse(hub.public_config, headers={"Cache-Control": "public, max-age=300"})

    @app.get("/api/municipalities")
    async def municipalities():
        return Response(hub.outlines, media_type="application/geo+json",
                        headers={"Cache-Control": "public, max-age=3600"})

    # ---- where
    @app.get("/api/geocode")
    async def geocode(q: str = Query(min_length=3, max_length=200)):
        try:
            results = await hub.geocoder.search(q.strip())
        except GeocodeError:
            return _err(502, "geocoder_unavailable",
                        "Address search isn't working right now. Drop a pin on the map instead.")
        return {"results": results}

    @app.get("/api/resolve")
    async def resolve_point(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180)):
        bad = hub.check_point(lat, lng)
        if bad:
            return JSONResponse({"status": "outside", "municipality": None, "road": None, "road_offer": None})
        return resolve(cfg, hub.geo, lat, lng)

    # ---- what
    @app.get("/api/services/{member}")
    async def services(member: str, scope: Optional[str] = Query(None, pattern="^(all|road)$")):
        if member not in cfg.members:
            return _err(404, "unknown_member", "Unknown service provider.")
        try:
            items = await hub.pinpoint.services(member)
        except UpstreamError:
            return hub.unavailable(member)
        if scope == "road":
            road = set(cfg.members[member].road_categories)
            items = [s for s in items if s["service_code"] in road]
        return {"member": member_public(cfg, member), "services": items}

    @app.post("/api/route")
    async def route(body: RouteIn):
        result = await hub.final_route(body)
        if isinstance(result, JSONResponse):
            return result
        d, service = result
        return {**d.public(cfg), "service": service}

    # ---- submit
    @app.post("/api/submit")
    async def submit(body: SubmitIn):
        result = await hub.final_route(body)
        if isinstance(result, JSONResponse):
            return result
        d, service = result
        if d.action == "agency":
            return JSONResponse({"outcome": "agency", **d.public(cfg)}, status_code=409)
        if (body.target_member and body.target_member != d.member) or (
                body.target_service_code and body.target_service_code != d.service_code):
            return JSONResponse({"outcome": "route_changed", "route": {**d.public(cfg), "service": service}},
                                status_code=409)
        answers, problems = check_answers(service, body.attributes)
        if problems:
            return JSONResponse({"outcome": "invalid", "error": "invalid",
                                 "message": "Please check the highlighted fields.", "fields": problems},
                                status_code=422)
        try:
            photos = validate_photos(body.photos)
        except MediaError as exc:
            return JSONResponse({"outcome": "invalid", "error": "invalid", "message": str(exc),
                                 "fields": [{"field": "photos", "message": str(exc)}]}, status_code=422)

        payload: Dict[str, Any] = {
            "service_code": d.service_code,
            "lat": body.lat,
            "long": body.lng,
            "description": body.description,
            "preferred_language": body.language,
        }
        for k, v in (("address_string", body.address), ("first_name", body.first_name),
                     ("last_name", body.last_name), ("email", str(body.email) if body.email else None),
                     ("phone", body.phone)):
            if v:
                payload[k] = v
        if photos:
            payload["media_url"] = photos
        if answers:
            payload["attribute"] = answers

        mid = d.member
        m = cfg.members[mid]
        res = await hub.pinpoint.submit(mid, payload)
        who = member_public(cfg, mid)
        outcome = res["outcome"]
        if outcome == "filed":
            srid = res["service_request_id"]
            try:
                hub.index.add(srid, mid)
            except Exception:  # the report is filed; a lost index row only affects Find
                log.exception("index write failed", extra={"member": mid})
            log.info("report filed", extra={"member": mid, "reason": d.reason})
            return JSONResponse({"outcome": "filed", "service_request_id": srid, "member": who,
                                 "track_url": hub.track_url(mid, srid), "notice": res.get("service_notice"),
                                 "reason": d.reason, "road": d.road}, status_code=201)
        if outcome == "redirected":
            contacts = res.get("contacts") or []
            return JSONResponse({"outcome": "redirected", "member": who, "message": res.get("message"),
                                 "jurisdiction": res.get("jurisdiction"), "road": res.get("road"),
                                 "contacts": contacts}, status_code=409)
        if outcome == "rejected":
            return JSONResponse({"outcome": "rejected", "member": who, "messages": res["messages"]},
                                status_code=400)
        if outcome == "config_error":
            return JSONResponse({"outcome": "error", "member": who,
                                 "message": f"We couldn't send this to {m.display_name}. Your report wasn't sent."},
                                status_code=502)
        if outcome == "busy":
            return JSONResponse({"outcome": "busy", "member": who}, status_code=503,
                                headers={"Retry-After": "60"})
        return JSONResponse({"outcome": "unavailable", "member": who,
                             "maybe_filed": bool(res.get("maybe_filed")),
                             "message": f"{m.display_name}'s system didn't respond. Your report wasn't sent."},
                            status_code=504)

    # ---- find
    @app.get("/api/find")
    async def find(id: str = Query(min_length=1, max_length=64), redirect: bool = False):
        srid = id.strip()
        if not _SRID.match(srid):
            return _err(400, "bad_id", "That doesn't look like a reference number.")
        hit = hub.index.find(srid)
        mid = hit[0] if hit and hit[0] in cfg.members else None
        if mid is None:
            # Filed some other way (the town's own portal, a phone call): ask
            # each member. The token lookup reveals nothing but existence.
            mid = await hub.pinpoint.probe_owner(srid)
        if mid is None:
            return _err(404, "not_found",
                        "We couldn't find that reference number. Check it, or contact the town directly.")
        url = hub.track_url(mid, srid)
        if redirect:
            return RedirectResponse(url, status_code=302)
        return {"found": True, "service_request_id": srid, "member": member_public(cfg, mid), "track_url": url}

    # ---- county view
    @app.get("/api/overview")
    async def overview(towns: Optional[str] = Query(None, max_length=1000),
                       category: Optional[str] = Query(None, max_length=200),
                       status: Optional[str] = Query(None, max_length=40),
                       from_: Optional[str] = Query(None, alias="from", max_length=10),
                       to: Optional[str] = Query(None, max_length=10)):
        # Each town once, whatever the query repeats.
        selected = list(dict.fromkeys(t for t in (towns or "").split(",") if t)) or list(cfg.members)
        unknown = [t for t in selected if t not in cfg.members]
        if unknown:
            return _err(400, "unknown_member", "Unknown town in filter.")
        statuses = {s for s in (status or "").split(",") if s}
        if statuses - _STATUSES:
            return _err(400, "bad_status", "Status must be open, in_progress or closed.")
        today = datetime.now(timezone.utc).date()
        start = _parse_day(from_) or (today - timedelta(days=cfg.overview_days))
        end = _parse_day(to)
        if (from_ and not _parse_day(from_)) or (to and not end):
            return _err(400, "bad_date", "Dates must be YYYY-MM-DD.")
        # Every view reads the same cached window (overview_days back) and
        # narrows it here, so a visitor's dates never become new calls to a town.
        start = max(start, today - timedelta(days=cfg.overview_days))

        results = await asyncio.gather(*(hub.pinpoint.shared_requests(mid) for mid in selected))
        members_out, rows, categories = [], [], set()
        for mid, res in zip(selected, results):
            count = 0
            # Rows only from a town that has said yes to sharing.
            for r in (res.get("requests") or []) if res.get("state") == "ok" else []:
                srid = _s(r.get("service_request_id"), 100)
                if not srid:
                    continue
                st = r.get("status") if r.get("status") in _STATUSES else "open"
                name = _s(r.get("service_name")) or _s(r.get("service_code")) or "Other"
                categories.add(name)
                req_dt = _parse_ts(r.get("requested_datetime"))
                if end and req_dt and req_dt.date() > end:
                    continue
                if req_dt and req_dt.date() < start:
                    continue
                if category and name != category:
                    continue
                if statuses and st not in statuses:
                    continue
                count += 1
                rows.append({
                    "id": srid, "member": mid, "service_name": name, "status": st,
                    "closed_substatus": _s(r.get("closed_substatus"), 60),
                    "requested": req_dt.isoformat() if req_dt else None,
                    "updated": _s(r.get("updated_datetime"), 40),
                    "closed": _s(r.get("closed_datetime"), 40),
                    "lat": _f(r.get("lat")), "long": _f(r.get("long")),
                    "address": _s(r.get("address"), 300), "department": _s(r.get("department"), 120),
                    "url": hub.track_url(mid, srid),
                })
            members_out.append({**member_public(cfg, mid), "state": res["state"], "count": count,
                                "truncated": bool(res.get("truncated"))})
        rows.sort(key=lambda r: r["requested"] or "", reverse=True)
        by_town: Dict[str, int] = {}
        by_cat: Dict[str, int] = {}
        by_status: Dict[str, int] = {s: 0 for s in ("open", "in_progress", "closed")}
        for r in rows:
            by_town[r["member"]] = by_town.get(r["member"], 0) + 1
            by_cat[r["service_name"]] = by_cat.get(r["service_name"], 0) + 1
            by_status[r["status"]] += 1
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "from": start.isoformat(), "to": end.isoformat() if end else None,
            "members": members_out,
            "categories": sorted(categories),
            "counts": {"total": len(rows), "by_town": by_town,
                       "by_category": dict(sorted(by_cat.items(), key=lambda kv: -kv[1])),
                       "by_status": by_status},
            "requests": rows,
        }

    # ---- address search for the portal, by the front-door member
    # Address search and reverse geocoding, relayed to the front-door member
    # (frontdoor.member). The portal's other calls are answered in portal_api.

    async def relay(request: Request, path: str, *, params: Optional[dict] = None,
                    body: bool = False, timeout: float = 10.0):
        mid = cfg.portal_member()
        peer = request.client.host if request.client else None
        resp = await hub.pinpoint.relay(
            mid, request.method, path, params=params,
            content=await request.body() if body else None,
            content_type=request.headers.get("content-type") if body else None,
            client_ip=hub.client_ip.resolve(peer, request.headers.get("x-forwarded-for")),
            timeout=timeout)
        if resp is None:
            return _err(502, "unavailable", f"{cfg.members[mid].display_name}'s system didn't respond.")
        if not resp.headers.get("content-type", "").startswith("application/json"):
            return _err(502, "bad_response", "Unexpected answer from the town's system.")
        return Response(resp.content, status_code=resp.status_code, media_type="application/json",
                        headers={"Cache-Control": "no-store"})

    def inside(resp: Response) -> Response:
        """A geocoder answer outside the county reads as no answer."""
        if resp.status_code == 200:
            try:
                d = json.loads(resp.body)
                ok = cfg.county.contains(float(d["lat"]), float(d["lng"]))
            except (ValueError, KeyError, TypeError):
                ok = False
            if not ok:
                return JSONResponse({"detail": "Could not geocode address"}, status_code=404)
        return resp

    @app.get("/api/gis/geocode")
    async def gis_geocode(request: Request, address: str = Query(min_length=1, max_length=300)):
        return inside(await relay(request, "/api/gis/geocode", params={"address": address}))

    @app.get("/api/gis/reverse-geocode")
    async def gis_reverse_geocode(request: Request, lat: float = Query(ge=-90, le=90),
                                  lng: float = Query(ge=-180, le=180)):
        if not cfg.county.contains(lat, lng):
            return JSONResponse({"detail": "Could not reverse geocode coordinates"}, status_code=404)
        return await relay(request, "/api/gis/reverse-geocode", params={"lat": lat, "lng": lng})

    portal_api.install(app, hub)

    # Files at the root of the build (icons, manifest, service worker, licence
    # notices). Only plain names that exist there; never index.html itself.
    root_types = {".png": "image/png", ".json": "application/json", ".js": "text/javascript",
                  ".txt": "text/plain; charset=utf-8", ".ico": "image/x-icon", ".svg": "image/svg+xml"}

    @app.get("/{name}", include_in_schema=False)
    async def root_file(name: str):
        ext = os.path.splitext(name)[1].lower()
        f = web_dir / name
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$", name) or ext not in root_types \
                or name == "index.html" or not f.is_file():
            return _err(404, "not_found", "Not found.")
        return FileResponse(f, media_type=root_types[ext])

    app.add_middleware(Guard, hub=hub)
    return app


def _factory() -> FastAPI:  # uvicorn app.main:app
    return create_app()


app = None
if os.environ.get("HUB_CONFIG"):
    app = _factory()
