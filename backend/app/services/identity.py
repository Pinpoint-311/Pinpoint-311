"""Generic OIDC identity layer (Auth0 / Microsoft Entra ID / Okta / any OIDC).

The app already authenticates over OpenID Connect, so supporting multiple IdPs
is a matter of resolving each provider's issuer and using standard OIDC
**discovery** (`.well-known/openid-configuration`) for the authorize/token/
jwks/userinfo endpoints. Auth0 remains the default and behaves identically
(its discovery document yields the same endpoints the app used before, with a
hardcoded fallback if discovery is briefly unreachable).

Switching a live deployment to Entra or Okta is config-only, but the
interactive login/callback should be validated against a real tenant before
production (token verification here is standards-based and unit-tested).
"""

import logging
from typing import Any, Dict, Optional

import re

import httpx
import jwt

logger = logging.getLogger(__name__)

IDENTITY_PROVIDER_KEY = "IDENTITY_PROVIDER"

# cache of issuer_base -> discovery document
_discovery_cache: Dict[str, Dict[str, Any]] = {}

IDENTITY_CATALOG: Dict[str, Dict[str, Any]] = {
    "auth0": {
        "name": "Auth0",
        "description": "Auth0 by Okta — the default. Works with any Auth0 tenant.",
        "credential_fields": [
            {"key": "AUTH0_DOMAIN", "label": "Auth0 Domain", "secret": False},
            {"key": "AUTH0_CLIENT_ID", "label": "Client ID", "secret": False},
            {"key": "AUTH0_CLIENT_SECRET", "label": "Client Secret", "secret": True},
        ],
        "field_help": {
            "AUTH0_DOMAIN": "e.g. yourorg.us.auth0.com",
            "AUTH0_CLIENT_ID": "From your Auth0 Regular Web Application.",
            "AUTH0_CLIENT_SECRET": "From the same Auth0 application.",
        },
    },
    "entra": {
        "name": "Microsoft Entra ID",
        "description": "Azure AD / Entra ID — ideal for states already on Microsoft 365.",
        "credential_fields": [
            {"key": "ENTRA_TENANT_ID", "label": "Directory (tenant) ID", "secret": False},
            {"key": "ENTRA_CLIENT_ID", "label": "Application (client) ID", "secret": False},
            {"key": "ENTRA_CLIENT_SECRET", "label": "Client Secret", "secret": True},
            {"key": "ENTRA_AUTHORITY", "label": "Authority host (optional; Gov = login.microsoftonline.us)", "secret": False, "required": False},
        ],
        "field_help": {
            "ENTRA_TENANT_ID": "Directory (tenant) ID from the Entra admin center.",
            "ENTRA_CLIENT_ID": "App registration's Application (client) ID.",
            "ENTRA_CLIENT_SECRET": "A client secret from the app registration.",
            "ENTRA_AUTHORITY": "Leave blank for commercial cloud; use login.microsoftonline.us for Azure Government.",
        },
    },
    "okta": {
        "name": "Okta",
        "description": "Okta / Okta for Government (FedRAMP).",
        "credential_fields": [
            {"key": "OKTA_ISSUER", "label": "Issuer URL", "secret": False},
            {"key": "OKTA_CLIENT_ID", "label": "Client ID", "secret": False},
            {"key": "OKTA_CLIENT_SECRET", "label": "Client Secret", "secret": True},
        ],
        "field_help": {
            "OKTA_ISSUER": "e.g. https://your-org.okta.com/oauth2/default",
            "OKTA_CLIENT_ID": "From your Okta OIDC Web app.",
            "OKTA_CLIENT_SECRET": "From the same Okta app.",
        },
    },
    "oidc": {
        "name": "Generic OIDC",
        "description": "Any OpenID Connect provider via its issuer URL.",
        "credential_fields": [
            {"key": "OIDC_ISSUER", "label": "Issuer URL", "secret": False},
            {"key": "OIDC_CLIENT_ID", "label": "Client ID", "secret": False},
            {"key": "OIDC_CLIENT_SECRET", "label": "Client Secret", "secret": True},
        ],
        "field_help": {
            "OIDC_ISSUER": "The provider's issuer (must serve /.well-known/openid-configuration).",
            "OIDC_CLIENT_ID": "OAuth client id.",
            "OIDC_CLIENT_SECRET": "OAuth client secret.",
        },
    },
}


def catalog_for_api():
    return [{"provider": k, **v} for k, v in IDENTITY_CATALOG.items()]


async def resolve_identity_config(db=None) -> Optional[Dict[str, Any]]:
    """Resolve the active identity provider + its OIDC parameters from secrets.
    Returns None if the selected provider isn't configured."""
    from app.services.secret_manager import get_secret

    provider = (await get_secret(IDENTITY_PROVIDER_KEY)) or "auth0"
    provider = provider.strip().lower()

    if provider == "auth0":
        domain = await get_secret("AUTH0_DOMAIN")
        cid = await get_secret("AUTH0_CLIENT_ID")
        secret = await get_secret("AUTH0_CLIENT_SECRET")
        if not all([domain, cid, secret]):
            return None
        return {
            "provider": "auth0", "domain": domain, "client_id": cid, "client_secret": secret,
            "issuer_base": f"https://{domain}",
            "extra_authorize_params": {"audience": f"https://{domain}/api/v2/"},
        }
    if provider == "entra":
        tenant = await get_secret("ENTRA_TENANT_ID")
        cid = await get_secret("ENTRA_CLIENT_ID")
        secret = await get_secret("ENTRA_CLIENT_SECRET")
        if not all([tenant, cid, secret]):
            return None
        authority = (await get_secret("ENTRA_AUTHORITY")) or "login.microsoftonline.com"
        tenant = tenant.strip()
        allowed = (await get_secret("ENTRA_ALLOWED_TENANTS")) or ""
        return {
            "provider": "entra", "client_id": cid, "client_secret": secret,
            "issuer_base": f"https://{authority}/{tenant}/v2.0",
            # Without it Microsoft signs in whichever account the browser is
            # already signed in to, and staff on a shared or personal machine
            # cannot switch to another. The picker lists that account first,
            # so the usual sign-in is still one click.
            "extra_authorize_params": {"prompt": "select_account"},
            # "organizations" (or "common") lets people from other Microsoft
            # 365 organizations sign in -- a pilot's partners, a school. See
            # verify_oidc_token for what that changes about trusting a token.
            "multi_tenant": tenant.lower() in MULTI_TENANT_SEGMENTS,
            "allowed_tenants": {t.strip().lower() for t in allowed.split(",") if t.strip()},
        }
    if provider in ("okta", "oidc"):
        prefix = provider.upper()
        issuer = await get_secret(f"{prefix}_ISSUER")
        cid = await get_secret(f"{prefix}_CLIENT_ID")
        secret = await get_secret(f"{prefix}_CLIENT_SECRET")
        if not all([issuer, cid, secret]):
            return None
        return {
            "provider": provider, "client_id": cid, "client_secret": secret,
            "issuer_base": issuer.rstrip("/"),
            # Signing out of Pinpoint does not end the provider's session, so
            # on a shared front-desk machine the next person to click Sign in
            # was silently signed in as the last one. Okta has no account
            # picker; asking for credentials each time is the safe default.
            "extra_authorize_params": {"prompt": "login"},
        }
    return None


async def get_oidc_metadata(config: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch (and cache) the OIDC discovery document for this provider.
    Falls back to Auth0's conventional endpoints if discovery is unreachable."""
    issuer_base = config["issuer_base"]
    if issuer_base in _discovery_cache:
        return _discovery_cache[issuer_base]
    url = f"{issuer_base}/.well-known/openid-configuration"
    try:
        # SSRF guard: the issuer is admin-supplied — refuse URLs that resolve
        # to internal/loopback/metadata addresses (same policy as connectors).
        from app.integrations.base import _assert_public_url
        _assert_public_url(url)
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            meta = resp.json()
    except Exception as e:
        from app.integrations.base import UnsafeURLRefused
        if isinstance(e, UnsafeURLRefused):
            # The guard refused the host itself. The fallback below builds its
            # URLs from that same host, so falling back would hand the refused
            # address straight to the token exchange.
            raise
        if config["provider"] == "auth0":
            # Backward-compatible fallback: Auth0's fixed endpoint scheme
            domain = config["domain"]
            meta = {
                "authorization_endpoint": f"https://{domain}/authorize",
                "token_endpoint": f"https://{domain}/oauth/token",
                "jwks_uri": f"https://{domain}/.well-known/jwks.json",
                "userinfo_endpoint": f"https://{domain}/userinfo",
                "issuer": f"https://{domain}/",
            }
        else:
            raise
    _discovery_cache[issuer_base] = meta
    return meta


def clear_discovery_cache():
    _discovery_cache.clear()



# Entra authority segments that accept accounts from any organization.
# "consumers" (personal accounts only) is not one: staff sign in with work or
# school accounts.
MULTI_TENANT_SEGMENTS = {"organizations", "common"}
# The tenant every personal Microsoft account (outlook.com, live.com) signs in
# through. "common" admits them; a 311 staff login is never one.
MSA_CONSUMER_TENANT = "9188040d-6c67-4c5b-b112-36a304b66dad"
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _check_multi_tenant(claims: Dict[str, Any], issuer_template: str, config: Dict[str, Any]) -> Dict[str, Any]:
    """The checks a single-tenant issuer comparison does, for "organizations".

    Discovery for /organizations/v2.0 names the issuer as a template,
    https://login.microsoftonline.com/{tenantid}/v2.0, while every real token
    names the tenant that signed in, so comparing the two literally refused
    every sign-in ("Invalid token issuer"). The token's issuer must be that
    template with its own `tid` -- the signature, already checked against
    Microsoft's shared keys, is what makes `tid` trustworthy.

    Then the part that matters for security. In one tenant, the directory's
    admins are the town's admins. Across all of them, any organization's admin
    -- including one somebody creates for free -- controls what their own
    users' tokens say. Two consequences:

      * the `email` claim is whatever that admin typed into the user's mail
        attribute, so matching staff by it would let an outsider sign in as
        any member of staff by naming their address ("nOAuth"). It is trusted
        only when Microsoft marks the address's domain as verified by the
        tenant (`xms_edov`); otherwise the account is matched by its sign-in
        name (UPN), whose domain the tenant must own;
      * ENTRA_ALLOWED_TENANTS (tenant IDs, comma-separated), when set, admits
        only those organizations.

    The caller also binds each staff account to the first tenant and object
    id it signs in with (`subject_binding`).
    """
    from fastapi import HTTPException

    tid = str(claims.get("tid") or "").strip().lower()
    if not _GUID.match(tid):
        raise HTTPException(status_code=401, detail="Invalid token issuer")
    if claims.get("iss") != issuer_template.replace("{tenantid}", tid):
        raise HTTPException(status_code=401, detail="Invalid token issuer")
    if tid == MSA_CONSUMER_TENANT:
        raise HTTPException(status_code=403, detail="Sign in with a work or school account, not a personal Microsoft account.")
    allowed = config.get("allowed_tenants") or set()
    if allowed and tid not in allowed:
        raise HTTPException(status_code=403, detail="Your organization is not set up to sign in here.")

    claims = dict(claims)
    if claims.get("email") and claims.get("xms_edov") not in (True, "true", "True", 1, "1"):
        claims.pop("email")
    oid = str(claims.get("oid") or "").strip().lower()
    if not _GUID.match(oid):
        raise HTTPException(status_code=401, detail="Token validation failed: no object id")
    claims["subject_binding"] = f"entra:{tid}:{oid}"
    return claims


def _env_flag(name: str) -> bool:
    import os
    return (os.environ.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}


def _with_email(claims: Dict[str, Any], provider: str = "") -> Dict[str, Any]:
    """Fill in `email` from the provider's equivalent claim when it is absent.

    The caller matches the signed-in person to a staff account by email and
    refuses the login without one. Auth0 always sends `email`; Entra ID
    frequently does not -- a work account only gets the claim if the directory
    has a `mail` attribute set or an admin added the optional claim, so a
    perfectly valid sign-in arrived with no email and was turned away with
    "Email not provided by identity provider".

    `preferred_username` (and `upn`) carry the user principal name, which for
    these accounts is the address staff know themselves by. Only accept it when
    it is actually address-shaped: a UPN can be a bare username on some
    directories, and matching that against the staff table would be wrong.
    """
    if claims.get("email"):
        return claims

    # Who attests to the identifier decides whether it can stand in for an
    # email address, and that differs by provider.
    #
    # On Entra and Okta the UPN is set by the directory. A person cannot choose
    # their own, so matching a staff account by it is as good as matching by a
    # verified address -- and those are the providers this fallback was written
    # for, because Entra omits `email` unless the directory has a mail
    # attribute or an admin adds the optional claim.
    #
    # Generic OIDC is the one that cannot be assumed. The issuer is whatever
    # URL an administrator typed, and if it happens to be a self-signup
    # provider that lets a user pick their own `preferred_username`, then
    # registering there as somebody else's work address would sign the
    # registrant in as that member of staff. Nothing in the token says which
    # kind of issuer it is -- `email_verified` says nothing about
    # `preferred_username` -- so it has to be a deployment's decision, and the
    # default is the careful one. A town whose generic OIDC issuer is its own
    # directory sets OIDC_USERNAME_IS_VERIFIED=1.
    if provider == "oidc" and not _env_flag("OIDC_USERNAME_IS_VERIFIED"):
        logger.info(
            "[identity] generic OIDC token carried no email claim and the "
            "username fallback is off; set OIDC_USERNAME_IS_VERIFIED=1 only if "
            "this issuer controls its usernames"
        )
        return claims

    for fallback in ("preferred_username", "upn", "unique_name"):
        value = claims.get(fallback)
        if isinstance(value, str) and "@" in value.strip("@"):
            claims = dict(claims)
            claims["email"] = value
            return claims
    return claims


async def verify_oidc_token(token: str, config: Dict[str, Any]) -> Dict[str, Any]:
    """Standards-based OIDC token verification: RS256 via the provider's JWKS,
    audience = client_id, issuer from discovery."""
    from fastapi import HTTPException

    meta = await get_oidc_metadata(config)
    # PyJWT treats issuer=None as "do not check the issuer", so a discovery
    # document without one would have quietly turned the check off. Entra signs
    # every tenant's tokens with the same keys; the issuer is what says the
    # token came from THIS town's tenant. No issuer, no sign-in.
    issuer = meta.get("issuer")
    if not issuer:
        raise HTTPException(status_code=401, detail="Identity provider names no issuer; refusing the token")
    multi_tenant = bool(config.get("multi_tenant")) and "{tenantid}" in issuer
    # SSRF guard: jwks_uri comes from the discovery doc of an admin-supplied
    # issuer — refuse internal/loopback/metadata targets before fetching keys.
    from app.integrations.base import _assert_public_url
    _assert_public_url(meta["jwks_uri"])
    async with httpx.AsyncClient(timeout=10.0) as client:
        jwks_resp = await client.get(meta["jwks_uri"])
        jwks_resp.raise_for_status()
        jwks = jwks_resp.json()

    kid = jwt.get_unverified_header(token).get("kid")
    key = None
    for jwk in jwks.get("keys", []):
        if jwk.get("kid") == kid:
            key = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
            break
    if not key:
        raise HTTPException(status_code=401, detail="Unable to find appropriate signing key")

    try:
        claims = jwt.decode(
            token, key, algorithms=["RS256"],
            audience=config["client_id"],
            # Multi-tenant: the issuer is checked against the token's own
            # tenant just below, where PyJWT's literal comparison cannot.
            issuer=None if multi_tenant else issuer,
            # PyJWT checks exp/iss/aud only when the claim is present; an ID
            # token with no exp would otherwise be good forever. OIDC Core
            # makes all three mandatory, so requiring them refuses nothing real.
            options={"require": ["exp", "iss", "aud"], "verify_iss": not multi_tenant},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except jwt.InvalidAudienceError:
        raise HTTPException(status_code=401, detail="Invalid token audience")
    except jwt.InvalidIssuerError:
        raise HTTPException(status_code=401, detail="Invalid token issuer")
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Token validation failed: {str(e)}")

    if multi_tenant:
        claims = _check_multi_tenant(claims, issuer, config)

    # Outside the try: a normalisation bug here must not be reported as a
    # failed signature check.
    return _with_email(claims, config.get("provider", ""))
