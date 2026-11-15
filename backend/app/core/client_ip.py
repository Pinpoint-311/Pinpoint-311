"""One answer to "which address is this call actually coming from".

Every deployment runs behind Caddy on a compose network, so
``request.client.host`` is Caddy's container address -- 172.19.0.x, identical
for every resident in town. Reading it directly is what made the rate limits
one town-wide bucket (one script filing reports blocked the whole town) and
what made the audit trail useless (every admin action recorded the same IP).

The obvious fix -- "take the first entry of X-Forwarded-For" -- is worse than
the bug. Caddy *appends* to whatever header the client sent, and no
``trusted_proxies`` is configured, so a client sending
``X-Forwarded-For: 8.8.8.8`` puts 8.8.8.8 in the leftmost position. Trusting
that entry lets an attacker write any address they like into admin audit rows
and mint a fresh, unlimited rate-limit bucket per forged address.

So this module resolves the caller the only way that is sound:

  * If the immediate peer is NOT a trusted proxy, the connection is direct and
    X-Forwarded-For is unverifiable hearsay. It is ignored entirely and the
    peer address is the caller.
  * If the peer IS a trusted proxy, then the rightmost entries of
    X-Forwarded-For were written by proxies we trust. With one proxy in front
    (the default), the LAST entry is the address Caddy itself observed -- the
    real client -- and everything to its left is client-supplied and ignored.

THE ASSUMPTION, stated plainly: the trusted set below must contain only
addresses that cannot be reached directly by an untrusted client. The default
set is loopback plus the RFC1918/ULA ranges the compose network lives in, which
holds as long as the container port is not published straight onto the public
internet. A deployment that fronts the app with something else sets:

  TRUSTED_PROXY_CIDRS  comma-separated CIDRs (or bare addresses) to trust
  TRUSTED_PROXY_HOPS   how many trusted proxies append a hop (default 1)

Set TRUSTED_PROXY_CIDRS to an empty string to trust nothing, which makes every
caller their peer address and forfeits per-resident keying rather than
accepting a forgeable one.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from typing import List, Optional, Sequence

logger = logging.getLogger(__name__)

# Loopback, RFC1918, and the IPv6 unique-local range. These are where a reverse
# proxy on the same host or the same docker network lives; none of them is
# routable from the public internet.
DEFAULT_TRUSTED_PROXY_CIDRS = (
    "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"
)

# Caddy is the single hop in front of the app.
DEFAULT_TRUSTED_PROXY_HOPS = 1

# An address written into an audit column; the columns are sized for one.
_MAX_LEN = 64


def _parse_address(value: str) -> Optional[ipaddress._BaseAddress]:
    """An IP address from one X-Forwarded-For element, or None if it isn't one.

    Handles the shapes proxies actually emit: a bare address, a bracketed IPv6
    literal, an ``addr:port`` pair, and a zone-suffixed IPv6 address. Anything
    else -- an obfuscated identifier, "unknown", a hostname, a junk string an
    attacker pushed in -- is not an address and is dropped rather than
    propagated into an audit row.
    """
    text = (value or "").strip()
    if not text:
        return None
    if text.startswith("["):
        # [2001:db8::1]:443
        closing = text.find("]")
        if closing == -1:
            return None
        text = text[1:closing]
    elif text.count(":") == 1:
        # IPv4:port. A bare IPv6 address has more than one colon, so this
        # cannot strip a real address's tail.
        text = text.split(":", 1)[0]
    text = text.split("%", 1)[0]  # fe80::1%eth0
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


# Resolved hostnames, with a short time to live.
#
# A container's address is not stable across restarts, so naming the edge by
# CIDR means re-writing config whenever Docker renumbers it -- and the usual
# response to that is to widen the range back out to the /12, which is the
# problem this exists to solve. A name stays correct: Docker's embedded DNS on
# a user-defined network resolves a container or service name to its current
# address. The TTL keeps it to roughly one lookup per name per minute rather
# than one per request, while still following a restart within a minute.
_HOST_CACHE: dict = {}
_HOST_TTL_SECONDS = 60


def _resolve_host(name: str) -> List[ipaddress._BaseNetwork]:
    """Every current address for a hostname, as single-address networks.

    A name that does not resolve contributes nothing. That is the safe
    direction: an unresolvable entry narrows what is trusted, where ignoring
    the error and falling back to a default range would widen it.
    """
    import socket
    import time

    now = time.time()
    cached = _HOST_CACHE.get(name)
    if cached and cached[0] > now:
        return cached[1]

    networks: List[ipaddress._BaseNetwork] = []
    try:
        for family, _type, _proto, _canon, sockaddr in socket.getaddrinfo(
            name, None, proto=socket.IPPROTO_TCP
        ):
            try:
                networks.append(ipaddress.ip_network(sockaddr[0], strict=False))
            except ValueError:
                continue
    except OSError as exc:
        logger.warning(
            "TRUSTED_PROXY_CIDRS: %r did not resolve (%s); trusting nothing for it",
            name, exc,
        )

    _HOST_CACHE[name] = (now + _HOST_TTL_SECONDS, networks)
    return networks


def _parse_networks(raw: str) -> List[ipaddress._BaseNetwork]:
    networks: List[ipaddress._BaseNetwork] = []
    for chunk in (raw or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            networks.append(ipaddress.ip_network(chunk, strict=False))
            continue
        except ValueError:
            pass
        # Not an address or CIDR. Treat it as a hostname -- the edge container
        # or service name -- rather than discarding it, so a deployment can
        # name its one proxy instead of trusting the whole bridge it shares
        # with every other tenant.
        resolved = _resolve_host(chunk)
        if resolved:
            networks.extend(resolved)
        else:
            logger.warning("ignoring unresolvable TRUSTED_PROXY_CIDRS entry: %r", chunk)
    return networks


def trusted_proxy_networks() -> Sequence[ipaddress._BaseNetwork]:
    """The networks whose X-Forwarded-For header is believed.

    Read from the environment on every call rather than cached at import: this
    is not hot enough to matter (a handful of CIDRs, parsed per request) and a
    cache would make the setting untestable and un-reloadable.
    """
    raw = os.environ.get("TRUSTED_PROXY_CIDRS")
    if raw is None:
        raw = DEFAULT_TRUSTED_PROXY_CIDRS
    return _parse_networks(raw)


def trusted_proxy_hops() -> int:
    """How many trusted proxies append to X-Forwarded-For. At least one."""
    raw = os.environ.get("TRUSTED_PROXY_HOPS")
    if not raw:
        return DEFAULT_TRUSTED_PROXY_HOPS
    try:
        return max(1, int(raw))
    except ValueError:
        logger.warning("TRUSTED_PROXY_HOPS is not a number: %r", raw)
        return DEFAULT_TRUSTED_PROXY_HOPS


def is_trusted_proxy(address: Optional[str]) -> bool:
    """Whether a connection from this address may speak for someone else."""
    parsed = _parse_address(address or "")
    if parsed is None:
        return False
    return any(parsed in network for network in trusted_proxy_networks())


def resolve_client_ip(
    peer: Optional[str], forwarded_for: Optional[str]
) -> Optional[str]:
    """The caller's address, given the socket peer and the raw header.

    Split out from `client_ip` so the rule can be tested without conjuring a
    Request, and so the two callers that already had a Request-free shape can
    use it.
    """
    peer_address = _parse_address(peer or "")
    peer_text = str(peer_address) if peer_address is not None else None

    if peer_address is None or not is_trusted_proxy(peer):
        # Direct connection (or an unparseable peer). Nothing has vouched for
        # the header, so it says nothing.
        return peer_text

    entries = [
        parsed
        for parsed in (_parse_address(part) for part in (forwarded_for or "").split(","))
        if parsed is not None
    ]
    if not entries:
        # Trusted proxy that forwarded no header. Its own address is the only
        # thing we know.
        return peer_text

    index = len(entries) - trusted_proxy_hops()
    if index < 0:
        # Fewer hops recorded than there are trusted proxies in front of us:
        # the header did not come through the path we were told to expect, so
        # every entry in it is unattributable. Fail closed to the peer rather
        # than promote a client-supplied value.
        logger.warning(
            "X-Forwarded-For has %d entries but %d trusted hops are configured; "
            "ignoring the header",
            len(entries),
            trusted_proxy_hops(),
        )
        return peer_text

    return str(entries[index])[:_MAX_LEN]


def client_ip(request) -> Optional[str]:
    """The caller's address for a Starlette/FastAPI request.

    The parameter is named `request` on purpose and must stay that way: slowapi
    inspects a key function's signature and passes the Request only when the
    parameter carries that exact name (slowapi/extension.py __evaluate_limits).
    Rename it and every limit silently starts keying on a TypeError.
    """
    peer = request.client.host if getattr(request, "client", None) else None
    return resolve_client_ip(peer, request.headers.get("X-Forwarded-For"))


def rate_limit_key(request) -> str:
    """slowapi key function: the caller's address, never empty.

    slowapi skips a limit whose key is falsy ("Skipping limit ... Empty value
    found in parameters"), so an unresolvable caller must land in a shared
    bucket rather than in no bucket at all.
    """
    return limit_key(client_ip(request)) or "unknown-client"


def limit_key(ip: Optional[str]) -> Optional[str]:
    """Who a limit counts: an IPv4 address, or an IPv6 client's /64.

    One IPv6 subscriber usually holds a whole /64, so counting single
    addresses would hand them billions of fresh buckets. An IPv4-mapped
    address (::ffff:a.b.c.d) is that IPv4 client. Same rule as the hub's
    ratelimit.limit_key.
    """
    if not ip:
        return ip
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.version == 6:
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)
