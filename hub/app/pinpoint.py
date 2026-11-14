"""Talking to each member's own Pinpoint 311 over its Open311 (GeoReport v2) API.

- categories: GET services.json + services/{code}.json, cached 5 minutes
- filing:     POST requests.json, once (never retried: a retry after a timeout
              could file the same pothole twice)
- county view: GET partner/requests, cached 60 seconds
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import httpx

from .config import HubConfig

log = logging.getLogger("hub.pinpoint")

TIMEOUT = httpx.Timeout(10.0)
SERVICES_TTL = 300.0
PARTNER_TTL = 60.0
NOT_FOUND_TTL = 60.0
USER_AGENT = "PinpointHub/1.0"


class UpstreamError(Exception):
    """kind: unavailable | misconfigured | not_shared | not_found | bad_response"""

    def __init__(self, kind: str, status: Optional[int] = None):
        super().__init__(kind)
        self.kind = kind
        self.status = status


class TTLCache:
    """Small async cache: one fetch in flight per key; stale value kept for fallback.

    At most `size` keys: the least recently written goes first. A lock exists
    only while a fetch for its key is in flight.
    """

    def __init__(self, ttl: float, clock=time.monotonic, size: int = 256):
        self.ttl = ttl
        self.clock = clock
        self.size = size
        self.values: "OrderedDict[Any, Tuple[float, Any]]" = OrderedDict()
        # key -> [lock, callers using it]
        self.locks: Dict[Any, list] = {}

    def fresh(self, key) -> Optional[Any]:
        hit = self.values.get(key)
        if hit and self.clock() - hit[0] < self.ttl:
            return hit[1]
        return None

    def stale(self, key) -> Optional[Any]:
        hit = self.values.get(key)
        return hit[1] if hit else None

    def put(self, key, value: Any) -> None:
        self.values[key] = (self.clock(), value)
        self.values.move_to_end(key)
        while len(self.values) > self.size:
            self.values.popitem(last=False)

    async def get(self, key, fetch: Callable[[], Awaitable[Any]]) -> Any:
        value = self.fresh(key)
        if value is not None:
            return value
        entry = self.locks.setdefault(key, [asyncio.Lock(), 0])
        entry[1] += 1
        try:
            async with entry[0]:
                value = self.fresh(key)
                if value is not None:
                    return value
                value = await fetch()
                self.put(key, value)
                return value
        finally:
            entry[1] -= 1
            if entry[1] == 0 and self.locks.get(key) is entry:
                del self.locks[key]

    def clear(self) -> None:
        self.values.clear()


def county_lang(cfg: HubConfig, raw: Optional[str]) -> str:
    """One of the county's configured languages (exact, else its primary subtag), else "en".

    Languages are part of cache keys and of what the towns are asked, so only
    the configured few ever reach either.
    """
    allowed = cfg.county.languages
    raw = (raw or "").strip()
    if raw in allowed:
        return raw
    primary = raw.split("-")[0].lower()
    return primary if primary in allowed else "en"


def _dumps(value: Any) -> bytes:
    import json
    return json.dumps(value, separators=(",", ":")).encode()


def _json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None


def _messages(body: Any) -> List[str]:
    """Error text from either shape: [{"code","description"}] or {"detail": ...}."""
    out: List[str] = []
    if isinstance(body, list):
        for item in body:
            if isinstance(item, dict) and item.get("description"):
                out.append(str(item["description"]))
            elif isinstance(item, str):
                out.append(item)
    elif isinstance(body, dict):
        d = body.get("detail", body)
        if isinstance(d, str):
            out.append(d)
        elif isinstance(d, dict):
            msg = d.get("message") or d.get("description") or d.get("error")
            if msg:
                out.append(str(msg))
        elif isinstance(d, list):
            for item in d:
                if isinstance(item, dict):
                    out.append(str(item.get("msg") or item.get("description") or "Invalid value"))
                else:
                    out.append(str(item))
    return [m[:500] for m in out[:10]]


def _clean_contacts(raw: Any) -> List[Dict[str, Optional[str]]]:
    out = []
    if not isinstance(raw, list):
        return out
    for c in raw[:10]:
        if not isinstance(c, dict):
            continue
        item = {k: (str(c[k])[:300] if c.get(k) not in (None, "") else None)
                for k in ("name", "phone", "email", "url")}
        if item["url"] and not item["url"].startswith(("http://", "https://")):
            item["url"] = None
        if any(item.values()):
            out.append(item)
    return out


def parse_redirect(body: Any) -> Dict[str, Any]:
    """A 409 from Pinpoint: the structured detail if present, else the message list.

    Pinpoint's resident API answers {"detail": {"error": "redirected", ...}}.
    Its GeoReport v2 route answers [{"code": 409, "description": message,
    "redirect": {...}}] (1.9.0-rc21+; older builds sent the message alone), so
    all three are accepted.
    """
    detail = body.get("detail") if isinstance(body, dict) else None
    if detail is None and isinstance(body, list) and body and isinstance(body[0], dict) \
            and isinstance(body[0].get("redirect"), dict):
        detail = body[0]["redirect"]
    if isinstance(detail, dict):
        return {
            "jurisdiction": str(detail.get("jurisdiction") or "")[:200] or None,
            "message": str(detail.get("message") or "")[:1000] or None,
            "contacts": _clean_contacts(detail.get("contacts")),
            "road": str(detail.get("road") or "")[:200] or None,
        }
    msgs = _messages(body)
    return {"jurisdiction": None, "message": (msgs[0] if msgs else None), "contacts": [], "road": None}


class Pinpoint:
    def __init__(self, cfg: HubConfig, keys: Dict[str, Optional[str]],
                 transport: Optional[httpx.AsyncBaseTransport] = None):
        self.cfg = cfg
        self.keys = keys
        self.client = httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=False,
                                        headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        self.services_cache = TTLCache(SERVICES_TTL)
        self.partner_cache = TTLCache(PARTNER_TTL)
        # The portal's own shapes (GET /api/services/, settings, map config,
        # public request lists), fetched on residents' behalf.
        self.portal_cache = TTLCache(SERVICES_TTL)
        self.public_cache = TTLCache(PARTNER_TTL)
        # request id -> when every member last said it does not have it, so an
        # unknown id asked again (or guessed in a loop) is not re-asked of every town.
        self.not_found: "OrderedDict[str, float]" = OrderedDict()
        # member -> (when, "ok" | "unreachable" | "error <status>")
        self.health: Dict[str, Tuple[str, str]] = {}

    async def aclose(self) -> None:
        await self.client.aclose()

    def _url(self, mid: str, path: str) -> str:
        return self.cfg.members[mid].base_url + path

    def _mark(self, mid: str, state: str) -> None:
        self.health[mid] = (datetime.now(timezone.utc).isoformat(timespec="seconds"), state)

    async def _get(self, mid: str, path: str, params: Optional[dict] = None,
                   headers: Optional[dict] = None) -> httpx.Response:
        try:
            resp = await self.client.get(self._url(mid, path), params=params, headers=headers)
        except httpx.HTTPError as exc:
            self._mark(mid, "unreachable")
            log.warning("member unreachable", extra={"member": mid, "path": path.split("?")[0],
                                                      "error": type(exc).__name__})
            raise UpstreamError("unavailable")
        self._mark(mid, "ok" if resp.status_code < 500 else f"error {resp.status_code}")
        return resp

    # -- categories --------------------------------------------------------
    async def services(self, mid: str) -> List[Dict[str, Any]]:
        try:
            return await self.services_cache.get(mid, lambda: self._fetch_services(mid))
        except UpstreamError:
            stale = self.services_cache.stale(mid)
            if stale is not None:
                return stale
            raise

    async def _fetch_services(self, mid: str) -> List[Dict[str, Any]]:
        resp = await self._get(mid, "/api/open311/v2/services.json")
        body = _json(resp)
        if resp.status_code != 200 or not isinstance(body, list):
            log.warning("services list failed", extra={"member": mid, "status": resp.status_code})
            raise UpstreamError("unavailable", resp.status_code)
        items = []
        for s in body:
            if not isinstance(s, dict) or not s.get("service_code"):
                continue
            items.append({
                "service_code": str(s["service_code"]),
                "service_name": str(s.get("service_name") or s["service_code"]),
                "description": (str(s["description"]) if s.get("description") else None),
                # The portal's icon name, when the town's services.json carries one.
                "icon": (str(s["icon"])[:60] if isinstance(s.get("icon"), str) and s["icon"] else None),
                "metadata": s.get("metadata", True) is not False,
                "attributes": [],
                "location_mode": None,
            })
        sem = asyncio.Semaphore(6)

        async def definition(item):
            if not item["metadata"]:
                return
            async with sem:
                r = await self._get(mid, f"/api/open311/v2/services/{quote(item['service_code'], safe='')}.json")
                d = _json(r)
                if r.status_code == 200 and isinstance(d, dict):
                    item["attributes"] = _clean_attributes(d.get("attributes"))
                    item["location_mode"] = d.get("location_mode")
                elif r.status_code >= 500:
                    raise UpstreamError("unavailable", r.status_code)

        await asyncio.gather(*(definition(i) for i in items))
        for i in items:
            i.pop("metadata", None)
        return items

    async def service(self, mid: str, code: str) -> Optional[Dict[str, Any]]:
        for s in await self.services(mid):
            if s["service_code"] == code:
                return s
        return None

    # -- filing ------------------------------------------------------------
    async def submit(self, mid: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """POST once. Returns {"outcome": ..., ...}; never raises for upstream trouble."""
        key = self.keys.get(mid)
        if not key:
            log.error("member api key missing", extra={"member": mid, "env": self.cfg.members[mid].api_key_env})
            return {"outcome": "config_error"}
        body = {**payload, "api_key": key}
        started = time.monotonic()
        try:
            resp = await self.client.post(self._url(mid, "/api/open311/v2/requests.json"), json=body)
        except httpx.HTTPError as exc:
            self._mark(mid, "unreachable")
            log.warning("submit failed", extra={"member": mid, "error": type(exc).__name__,
                                                "ms": int((time.monotonic() - started) * 1000)})
            return {"outcome": "unavailable"}
        ms = int((time.monotonic() - started) * 1000)
        status = resp.status_code
        data = _json(resp)
        log.info("submit answered", extra={"member": mid, "status": status, "ms": ms})
        if status in (200, 201):
            self._mark(mid, "ok")
            first = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else (
                data if isinstance(data, dict) else None)
            srid = first.get("service_request_id") if first else None
            if not srid:
                log.error("submit answered without an id", extra={"member": mid, "status": status})
                return {"outcome": "unavailable", "maybe_filed": True}
            return {"outcome": "filed", "service_request_id": str(srid)[:100],
                    "service_notice": (str(first.get("service_notice"))[:500] if first.get("service_notice") else None)}
        if status == 409:
            return {"outcome": "redirected", **parse_redirect(data)}
        if status in (400, 422):
            return {"outcome": "rejected", "messages": _messages(data) or ["The town's system did not accept this report."]}
        if status in (401, 403):
            log.error("member refused the hub's api key", extra={"member": mid, "status": status})
            return {"outcome": "config_error"}
        if status == 429:
            return {"outcome": "busy"}
        if status >= 500:
            self._mark(mid, f"error {status}")
        else:
            log.error("unexpected submit status", extra={"member": mid, "status": status})
        return {"outcome": "unavailable"}

    # -- county view -------------------------------------------------------
    def sharing_since(self) -> str:
        """The one window every county view reads: overview_days back, from midnight UTC.

        Fixed per day, so each town is asked once a minute at most whatever
        dates a visitor picks; narrower ranges are filtered in the hub.
        """
        start = datetime.now(timezone.utc).date() - timedelta(days=self.cfg.overview_days)
        return f"{start.isoformat()}T00:00:00Z"

    async def shared_requests(self, mid: str) -> Dict[str, Any]:
        return await self.partner_requests(mid, self.sharing_since())

    async def partner_requests(self, mid: str, since: str) -> Dict[str, Any]:
        """{"state": ok|not_shared|unavailable|misconfigured, "requests": [...], "truncated": bool}"""
        async def fetch():
            key = self.keys.get(mid)
            if not key:
                return {"state": "misconfigured", "requests": []}
            try:
                # The key goes as a header: a query string lands in the town's access logs.
                resp = await self._get(mid, "/api/open311/v2/partner/requests",
                                       params={"since": since, "limit": 1000}, headers={"X-API-Key": key})
            except UpstreamError:
                return {"state": "unavailable", "requests": []}
            data = _json(resp)
            if resp.status_code == 200 and isinstance(data, dict):
                if data.get("sharing") is False:
                    return {"state": "not_shared", "requests": []}
                reqs = [r for r in (data.get("requests") or []) if isinstance(r, dict)]
                return {"state": "ok", "requests": reqs, "truncated": len(reqs) >= 1000}
            if resp.status_code == 403:
                detail = data.get("detail") if isinstance(data, dict) else None
                err = detail.get("error") if isinstance(detail, dict) else None
                if err == "not_shared" or (isinstance(data, list) and "not_shared" in str(data)):
                    return {"state": "not_shared", "requests": []}
                log.error("partner endpoint refused the key", extra={"member": mid, "status": 403})
                return {"state": "misconfigured", "requests": []}
            if resp.status_code == 401:
                log.error("partner endpoint refused the key", extra={"member": mid, "status": 401})
                return {"state": "misconfigured", "requests": []}
            log.warning("partner endpoint failed", extra={"member": mid, "status": resp.status_code})
            return {"state": "unavailable", "requests": []}

        # Failures are cached too (for the 60 s), so a dead town is not re-hit
        # by every page view.
        return await self.partner_cache.get((mid, since), fetch)

    # -- the page's shared portal components ---------------------------------
    async def relay(self, mid: str, method: str, path: str, *, params: Optional[dict] = None,
                    content: Optional[bytes] = None, content_type: Optional[str] = None,
                    client_ip: Optional[str] = None, timeout: float = 10.0) -> Optional[httpx.Response]:
        """One public, unauthenticated Pinpoint call made on the browser's behalf.

        Only what the town needs goes with it: the parameters the hub's route
        accepted, a photo body, and the resident's address as the single
        X-Forwarded-For entry, so the town's per-caller limits count residents
        rather than the hub. Never the browser's cookies, Authorization header
        or anything else it sent, and never an api_key. None when unreachable.
        """
        headers = {}
        if content_type:
            headers["Content-Type"] = content_type
        if client_ip:
            headers["X-Forwarded-For"] = client_ip
        try:
            return await self.client.request(method, self._url(mid, path), params=params, content=content,
                                             headers=headers, timeout=httpx.Timeout(timeout))
        except httpx.HTTPError as exc:
            log.warning("member unreachable", extra={"member": mid, "path": path, "error": type(exc).__name__})
            return None

    # -- the resident portal's own shapes ------------------------------------
    async def portal_services(self, mid: str, lang: str = "en") -> List[Dict[str, Any]]:
        """The member's categories exactly as its own portal gets them (GET /api/services/).

        Public on every Pinpoint. Cached 5 minutes per language; a stale copy
        is served while the town is briefly down.
        """
        lang = county_lang(self.cfg, lang)
        key = ("services", mid, lang)

        async def fetch():
            resp = await self._get_lang(mid, "/api/services/", lang)
            body = _json(resp)
            if resp.status_code != 200 or not isinstance(body, list):
                log.warning("portal services failed", extra={"member": mid, "status": resp.status_code})
                raise UpstreamError("unavailable", resp.status_code)
            return [s for s in body if isinstance(s, dict) and s.get("service_code")]

        try:
            return await self.portal_cache.get(key, fetch)
        except UpstreamError:
            stale = self.portal_cache.stale(key)
            if stale is not None:
                return stale
            raise

    async def portal_json(self, mid: str, path: str, cache: bool = True) -> Any:
        """A public GET whose answer is JSON (settings, map config), cached 5 minutes."""
        async def fetch():
            resp = await self._get(mid, path)
            body = _json(resp)
            if resp.status_code != 200 or body is None:
                raise UpstreamError("unavailable", resp.status_code)
            return body

        key = ("json", mid, path)
        if not cache:
            return await fetch()
        try:
            return await self.portal_cache.get(key, fetch)
        except UpstreamError:
            stale = self.portal_cache.stale(key)
            if stale is not None:
                return stale
            raise

    async def public_requests(self, mid: str) -> Optional[List[Dict[str, Any]]]:
        """The member's whole public request list (no personal data), cached 60 s; None when down.

        Always unfiltered, one cache entry per member: filters are applied by
        the caller, so visitors' query strings never multiply calls to a town.
        """
        key = ("public", mid)

        async def fetch():
            try:
                resp = await self._get(mid, "/api/open311/v2/public/requests")
            except UpstreamError:
                return None
            body = _json(resp)
            if resp.status_code != 200 or not isinstance(body, list):
                return None
            return [r for r in body if isinstance(r, dict) and r.get("service_request_id")]

        return await self.public_cache.get(key, fetch)

    async def road_check(self, mid: str, code: str, lat: float, lng: float,
                         client_ip: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """The member's own routing rules for a category at a point (POST /api/road-check).

        None when the member is unreachable or answers oddly: the caller falls
        back to the hub's own road data, as Pinpoint itself fails open.
        """
        resp = await self.relay(mid, "POST", "/api/road-check",
                                content=_dumps({"service_code": code, "lat": lat, "long": lng}),
                                content_type="application/json", client_ip=client_ip, timeout=8.0)
        if resp is None or resp.status_code != 200:
            return None
        body = _json(resp)
        if not isinstance(body, dict) or not isinstance(body.get("blocked"), bool):
            return None
        return body

    async def _get_lang(self, mid: str, path: str, lang: str) -> httpx.Response:
        try:
            resp = await self.client.get(self._url(mid, path), headers={"Accept-Language": lang})
        except httpx.HTTPError as exc:
            self._mark(mid, "unreachable")
            log.warning("member unreachable", extra={"member": mid, "path": path, "error": type(exc).__name__})
            raise UpstreamError("unavailable")
        self._mark(mid, "ok" if resp.status_code < 500 else f"error {resp.status_code}")
        return resp

    # -- find --------------------------------------------------------------
    async def probe_token(self, mid: str, srid: str) -> bool:
        try:
            resp = await self.client.get(self._url(mid, f"/api/open311/v2/tokens/{quote(srid, safe='')}.json"),
                                         timeout=httpx.Timeout(5.0))
        except httpx.HTTPError:
            return False
        if resp.status_code != 200:
            return False
        data = _json(resp)
        return isinstance(data, list) and any(
            isinstance(d, dict) and str(d.get("service_request_id", "")).upper() == srid.upper() for d in data)

    async def probe_owner(self, srid: str) -> Optional[str]:
        """The one member that has this request id, by asking them all; None otherwise.

        A miss is remembered for a minute (up to 5000 ids), so the same
        unknown id does not fan out to every town again.
        """
        k = srid.upper()
        at = self.not_found.get(k)
        if at is not None and time.monotonic() - at < NOT_FOUND_TTL:
            return None
        mids = list(self.cfg.members)
        found = await asyncio.gather(*(self.probe_token(m, srid) for m in mids))
        hits = [m for m, ok in zip(mids, found) if ok]
        if len(hits) == 1:
            self.not_found.pop(k, None)
            return hits[0]
        self.not_found[k] = time.monotonic()
        self.not_found.move_to_end(k)
        while len(self.not_found) > 5000:
            self.not_found.popitem(last=False)
        return None

    async def probe_all(self) -> None:
        async def one(mid):
            try:
                resp = await self.client.get(self._url(mid, "/api/open311/v2/services.json"),
                                             timeout=httpx.Timeout(5.0))
            except httpx.HTTPError:
                self._mark(mid, "unreachable")
                return
            self._mark(mid, "ok" if resp.status_code == 200 else f"error {resp.status_code}")
        await asyncio.gather(*(one(m) for m in self.cfg.members))


_DATATYPES = {"string", "text", "number", "datetime", "singlevaluelist", "multivaluelist"}


def _clean_attributes(raw: Any) -> List[Dict[str, Any]]:
    out = []
    if not isinstance(raw, list):
        return out
    for a in raw:
        if not isinstance(a, dict) or a.get("code") in (None, ""):
            continue
        if a.get("variable") is False:
            continue  # informational only; nothing to answer
        dt = a.get("datatype") if a.get("datatype") in _DATATYPES else "string"
        values = []
        for v in a.get("values") or []:
            if isinstance(v, dict) and v.get("key") not in (None, ""):
                values.append({"key": str(v["key"]), "name": str(v.get("name") or v["key"])})
        if dt in ("singlevaluelist", "multivaluelist") and not values:
            dt = "string"
        out.append({
            "code": str(a["code"]),
            "datatype": dt,
            "required": bool(a.get("required")),
            "placeholder": str(a.get("datatype_description") or ""),
            "order": a.get("order") if isinstance(a.get("order"), int) else 0,
            "label": str(a.get("description") or a["code"]),
            "values": values,
        })
    out.sort(key=lambda x: x["order"])
    return out
