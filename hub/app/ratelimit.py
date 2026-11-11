"""Per-client-IP sliding-window limits, in memory (one process, one container)."""
from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import deque
from typing import Deque, Dict, Iterable, List, Optional, Tuple

LIMITS: Dict[str, Tuple[int, float]] = {
    "submit": (6, 60.0),
    "geocode": (30, 60.0),
    "photo": (12, 60.0),
    "default": (120, 60.0),
}
_MAX_KEYS = 50_000


class ClientIP:
    """The resident's address: X-Forwarded-For is believed only from trusted proxies.

    Walks X-Forwarded-For from the right, skipping hops that are themselves
    trusted proxies; the first untrusted hop is the client. A peer outside the
    trusted ranges is the client no matter what headers it sends.
    """

    def __init__(self, cidrs: Iterable[str]):
        self.nets = [ipaddress.ip_network(c, strict=False) for c in cidrs]

    def trusted(self, ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(addr in n for n in self.nets)

    def resolve(self, peer: Optional[str], xff: Optional[str]) -> str:
        peer = peer or "unknown"
        if not xff or not self.trusted(peer):
            return peer
        hops: List[str] = [h.strip() for h in xff.split(",") if h.strip()]
        for hop in reversed(hops):
            try:
                ipaddress.ip_address(hop)
            except ValueError:
                return peer  # garbage header: do not trust any of it
            if not self.trusted(hop):
                return hop
        return hops[0] if hops else peer


class SlidingWindow:
    def __init__(self, limits: Optional[Dict[str, Tuple[int, float]]] = None, clock=time.monotonic):
        self.limits = dict(limits or LIMITS)
        self.clock = clock
        self.hits: Dict[Tuple[str, str], Deque[float]] = {}
        self.lock = threading.Lock()

    def check(self, bucket: str, key: str) -> Optional[int]:
        """Record a hit; None when allowed, else seconds until the next slot."""
        limit, window = self.limits.get(bucket, self.limits["default"])
        now = self.clock()
        with self.lock:
            if len(self.hits) > _MAX_KEYS:
                self._prune(now)
            q = self.hits.setdefault((bucket, key), deque())
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return max(1, math.ceil(q[0] + window - now))
            q.append(now)
            return None

    def _prune(self, now: float) -> None:
        longest = max(w for _, w in self.limits.values())
        for k in [k for k, q in self.hits.items() if not q or q[-1] <= now - longest]:
            del self.hits[k]
        if len(self.hits) > _MAX_KEYS:  # still flooded: start over rather than grow
            self.hits.clear()

    def reset(self) -> None:
        with self.lock:
            self.hits.clear()


def bucket_for(method: str, path: str) -> Optional[str]:
    if not path.startswith("/api/"):
        return None
    if path in ("/api/submit", "/api/open311/v2/portal/requests") and method == "POST":
        return "submit"
    if path in ("/api/geocode", "/api/gis/geocode", "/api/gis/reverse-geocode"):
        return "geocode"
    if path == "/api/open311/v2/photos/screen":
        return "photo"
    return "default"
