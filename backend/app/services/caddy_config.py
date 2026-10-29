"""The site snippet for a town's own domain, and nothing else.

Setting a custom domain used to regenerate the entire Caddyfile from a template
in the request handler. Five things were wrong with that, and they compound:

  1. It proxied the frontend to `frontend:5173` -- the Vite *dev* server. The
     real config uses `frontend:80`, which is nginx. So a successful reload
     would have returned 502 for every page.

  2. It dropped the security header block. Content-Security-Policy, HSTS,
     X-Content-Type-Options and the `-Server` suppression all vanish, silently,
     on the day somebody sets a domain.

  3. It dropped `import /etc/caddy/tenants/*.caddy` and the orchestrator panel
     block, so every provisioned town tenancy disappears from the reverse proxy.

  4. It wrote to `PROJECT_ROOT/Caddyfile`, defaulting to `/project/Caddyfile`.
     Compose mounts the repository's `./Caddyfile` into the *caddy* container.
     The backend container has no such path, so the write failed or landed
     somewhere nothing reads.

  5. It then POSTed the config to `http://caddy:2019/load`. Caddy's admin
     endpoint listens on `localhost:2019` *inside its own container* unless
     told otherwise, and the shipped Caddyfile never told it otherwise -- so
     the reload was refused every time, which is the symptom: "Caddyfile saved
     but could not reload Caddy automatically."

The fix is to stop rewriting the main config. Caddy already imports a directory
of tenant snippets; a town's domain is one more snippet. The base file keeps
owning the headers, the tenants import and the panel, and a domain change adds
or replaces one small file that cannot damage any of it.

Pure, so the rendering is testable without Caddy, a filesystem, or a container.
"""

from __future__ import annotations

import re
from typing import Optional

# A hostname, and nothing that could be read as Caddy syntax.
#
# This string is written into a config file that a server parses and acts on.
# A value containing a brace, a newline or a space is not a domain -- it is an
# attempt to add a directive, and `reverse_proxy` to an arbitrary host is the
# obvious one to add.
_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)"
    r"(?:\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))+$"
)

# Snippet filename, inside the directory the base Caddyfile imports.
SNIPPET_NAME = "custom-domain.caddy"

# Several deployments can share one Caddy and one snippet directory. Each then
# needs its own file -- with one shared name, the second town to save a domain
# replaced the first town's -- and its own upstreams: `backend:8000` resolves
# to whichever stack Caddy shares a network with, so a second town's domain
# served the first town's site. The defaults are the single-deployment case.


def snippet_name() -> str:
    import os
    name = os.environ.get("CADDY_SNIPPET_NAME", "").strip() or SNIPPET_NAME
    # A file name, not a path, and one the base file's `*.caddy` glob picks up.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.caddy", name):
        return SNIPPET_NAME
    return name


def upstreams() -> tuple:
    """(backend, frontend) as Caddy should reach this deployment."""
    import os
    backend = os.environ.get("CADDY_UPSTREAM_BACKEND", "").strip() or "backend:8000"
    frontend = os.environ.get("CADDY_UPSTREAM_FRONTEND", "").strip() or "frontend:80"
    for value in (backend, frontend):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}:[0-9]{1,5}", value):
            raise ValueError(f"not a host:port upstream: {value!r}")
    return backend, frontend


# Written by the watcher in the caddy service after every reload it runs.
RELOAD_STATUS_NAME = ".caddy-reload-status"


def reload_outcome(snippet_dir: str, since: float):
    """'ok' or 'failed' once Caddy has reloaded after `since`; None before.

    The status file is newer than the snippet only if the Caddy that wrote it
    watches this folder -- so a folder Caddy never reads stays None, and is
    reported as not served rather than as a success.
    """
    import os
    path = os.path.join(snippet_dir, RELOAD_STATUS_NAME)
    try:
        if os.path.getmtime(path) < since:
            return None
        with open(path, "r", encoding="utf-8") as handle:
            word = handle.read(32).strip()
    except OSError:
        return None
    return word if word in ("ok", "failed") else None


def serves(config: object, domain: str) -> bool:
    """Whether a loaded Caddy JSON config routes `domain` anywhere.

    A reload that succeeds proves only that Caddy accepted its config, not that
    the config includes the file this deployment wrote: a snippet written to a
    folder Caddy does not import reloads cleanly and serves nothing.
    """
    found = False

    def walk(node):
        nonlocal found
        if found:
            return
        if isinstance(node, dict):
            hosts = node.get("host")
            if isinstance(hosts, list) and domain in [str(h).lower() for h in hosts]:
                found = True
                return
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(config)
    return found


class InvalidDomain(ValueError):
    """The value is not a hostname we will write into a server config."""


def normalise_domain(value: Optional[str]) -> str:
    """Trim, lowercase, strip a scheme and any path. Raise if it is not a host.

    Admins paste what is in their address bar, so `https://town.nj.gov/` is the
    common input and rejecting it outright would be pedantry. Anything that is
    still not a hostname after that is refused rather than escaped -- there is
    no legitimate domain containing a brace.
    """
    if not value:
        raise InvalidDomain("No domain given")

    candidate = value.strip().lower()
    candidate = re.sub(r"^[a-z]+://", "", candidate)
    candidate = candidate.split("/")[0].split("?")[0].strip()
    # A port is a deployment detail, not part of the certificate's name.
    candidate = candidate.split(":")[0]

    if candidate in ("localhost", ""):
        raise InvalidDomain("A public domain is needed for a certificate")
    if not _HOSTNAME.match(candidate):
        raise InvalidDomain(f"{value!r} is not a valid domain name")
    return candidate


def render_snippet(domain: str, *, backend: Optional[str] = None,
                   frontend: Optional[str] = None,
                   primary_domain: Optional[str] = None) -> str:
    """One site block for the town's domain.

    Deliberately mirrors the base file's routing, including the port. The
    previous version's `frontend:5173` is the Vite dev server; production runs
    nginx on 80, and getting this wrong turns a domain change into a site-wide
    502 that looks like a DNS problem.

    Headers are not repeated here. They live in a shared snippet the base file
    defines, so there is exactly one Content-Security-Policy in the deployment
    and this file cannot quietly ship a weaker one.
    """
    domain = normalise_domain(domain)
    if backend is None or frontend is None:
        default_backend, default_frontend = upstreams()
        backend = backend or default_backend
        frontend = frontend or default_frontend
    if not primary_domain:
        import os
        primary_domain = os.environ.get("DOMAIN", "").strip()
    if primary_domain:
        try:
            if normalise_domain(primary_domain) == domain:
                return f"# Domain '{domain}' matches primary deployment domain in base Caddyfile.\n"
        except InvalidDomain:
            pass

    return (
        f"# Generated by Pinpoint when an administrator set the town's domain.\n"
        f"# Edited by hand? It will be overwritten the next time the domain is\n"
        f"# saved. Put durable changes in the base Caddyfile.\n"
        f"{domain} {{\n"
        f"    import pinpoint_site {backend} {frontend}\n"
        f"}}\n"
    )


# The thing that breaks next, and it breaks silently.
#
# An identity provider only redirects back to a URL on its own allow-list. Move
# the site to a new domain and the sign-in button starts sending staff to
# Auth0 or Entra, which then refuses to come back -- with an error page from
# the identity provider, on the identity provider's domain, saying nothing
# about Pinpoint. Nobody connects that to the domain change they made an hour
# ago, and it locks staff out of the tool they administer it with.
#
# Said at the moment the domain changes, because that is the only moment
# somebody is in a position to act on it.
SSO_CALLBACK_REMINDER = (
    "Update your sign-in provider before staff try to log in. Auth0 or "
    "Microsoft Entra will only return to a URL on its allow-list, so add "
    "the new domain's callback, logout and web-origin URLs there. Until you "
    "do, signing in will fail on the provider's own error page rather than "
    "on this one."
)


def describe_not_served(domain: str) -> dict:
    """Caddy reloaded, but the new config does not include this site."""
    return {
        "reloaded": True,
        "message": (
            f"The domain is saved, but the web server is not serving {domain}: it "
            "reloaded without the file this site wrote, so this server's proxy "
            "does not read that folder."
        ),
        "next_step": ("Ask whoever runs this server to have the proxy import this "
                      "site's domain file, then select Configure Domain again"),
        "also_update": SSO_CALLBACK_REMINDER,
    }


def describe_reload(ok: bool, detail: str = "") -> dict:
    """What to tell an administrator, in terms they can act on.

    The old message ended "Please run: docker-compose restart caddy" whether or
    not that was the problem, and reported `status: partial` for a change that
    had in fact done nothing at all.
    """
    if ok:
        return {
            "reloaded": True,
            "message": "Caddy picked up the new domain. The certificate is "
                       "issued on the first request, which can take a few seconds.",
            "next_step": None,
            "also_update": SSO_CALLBACK_REMINDER,
        }
    return {
        "reloaded": False,
        "message": (
            "The domain is saved, but Caddy did not reload, so it is not "
            "serving that name yet." + (f" ({detail})" if detail else "")
        ),
        # Named exactly, because "restart caddy" is not a thing a clerk can be
        # expected to translate into a command on the right machine.
        "next_step": "docker compose restart caddy",
        "also_update": SSO_CALLBACK_REMINDER,
    }
