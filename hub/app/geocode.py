"""Address search through the US Census geocoder (free, no key), proxied server-side.

Results outside the county's bounding box are dropped. Answers are cached in
memory (bounded, 24 h) so repeated searches do not reach the Census Bureau.
"""
from __future__ import annotations

import logging
import time
from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

import httpx

from .config import HubConfig

log = logging.getLogger("hub.geocode")

CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
CACHE_MAX = 2000
CACHE_TTL = 24 * 3600.0


class GeocodeError(Exception):
    pass


class Geocoder:
    def __init__(self, cfg: HubConfig, transport: Optional[httpx.AsyncBaseTransport] = None,
                 clock=time.monotonic):
        self.cfg = cfg
        self.clock = clock
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(8.0), transport=transport,
                                        follow_redirects=False,
                                        headers={"User-Agent": "PinpointHub/1.0", "Accept": "application/json"})
        self.cache: "OrderedDict[str, Tuple[float, List[Dict]]]" = OrderedDict()

    async def aclose(self) -> None:
        await self.client.aclose()

    async def search(self, q: str) -> List[Dict]:
        key = " ".join(q.lower().split())
        hit = self.cache.get(key)
        if hit and self.clock() - hit[0] < CACHE_TTL:
            self.cache.move_to_end(key)
            return hit[1]
        try:
            resp = await self.client.get(CENSUS_URL, params={
                "address": q, "benchmark": "Public_AR_Current", "format": "json"})
        except httpx.HTTPError as exc:
            log.warning("geocoder unreachable", extra={"error": type(exc).__name__})
            raise GeocodeError()
        if resp.status_code != 200:
            log.warning("geocoder failed", extra={"status": resp.status_code})
            raise GeocodeError()
        try:
            matches = resp.json()["result"]["addressMatches"]
        except (ValueError, KeyError, TypeError):
            log.warning("geocoder answered in an unexpected shape")
            raise GeocodeError()
        out = []
        for m in matches or []:
            try:
                lng = float(m["coordinates"]["x"])
                lat = float(m["coordinates"]["y"])
            except (KeyError, TypeError, ValueError):
                continue
            if not self.cfg.county.contains(lat, lng):
                continue
            out.append({"label": str(m.get("matchedAddress") or q)[:300], "lat": round(lat, 6), "lng": round(lng, 6)})
            if len(out) >= 8:
                break
        self.cache[key] = (self.clock(), out)
        self.cache.move_to_end(key)
        while len(self.cache) > CACHE_MAX:
            self.cache.popitem(last=False)
        return out
