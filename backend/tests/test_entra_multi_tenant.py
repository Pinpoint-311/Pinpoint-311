"""Entra with tenant "organizations": people from other organizations can sign in.

Discovery for /organizations/v2.0 names the issuer as a template,
https://login.microsoftonline.com/{tenantid}/v2.0, so a literal issuer check
refused every sign-in. And once any organization can sign in, any
organization's admin controls what its tokens claim, so the `email` claim
cannot pick the staff account ("nOAuth"). See identity._check_multi_tenant.
"""

import json
import time

import pytest

pytest.importorskip("fastapi.routing")
pytest.importorskip("jwt.api_jwt")
pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")

import jwt  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app.integrations import base as integrations_base  # noqa: E402
from app.services import identity  # noqa: E402

TEMPLATE = "https://login.microsoftonline.com/{tenantid}/v2.0"
TOWN = "11111111-2222-3333-4444-555555555555"
SCHOOL = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
OID = "99999999-8888-7777-6666-555555555555"
CLIENT_ID = "pinpoint-client"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def config(allowed=()):
    return {"provider": "entra", "issuer_base": "https://login.microsoftonline.com/organizations/v2.0",
            "client_id": CLIENT_ID, "multi_tenant": True, "allowed_tenants": set(allowed)}


def token(tid=SCHOOL, **overrides):
    now = int(time.time())
    claims = {"iss": TEMPLATE.replace("{tenantid}", tid), "aud": CLIENT_ID, "sub": "pairwise",
              "tid": tid, "oid": OID, "preferred_username": "teacher@school.example",
              "iat": now, "exp": now + 300}
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, _KEY, algorithm="RS256", headers={"kid": "k1"})


class _Resp:
    def raise_for_status(self):
        pass

    def json(self):
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_KEY.public_key()))
        jwk["kid"] = "k1"
        return {"keys": [jwk]}


class _Client:
    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url):
        return _Resp()


@pytest.fixture(autouse=True)
def discovery(monkeypatch):
    async def _meta(cfg):
        return {"issuer": TEMPLATE, "jwks_uri": "https://login.microsoftonline.com/organizations/discovery/v2.0/keys"}
    monkeypatch.setattr(identity, "get_oidc_metadata", _meta)
    monkeypatch.setattr(integrations_base, "_assert_public_url", lambda url: None)
    monkeypatch.setattr(identity.httpx, "AsyncClient", _Client)


@pytest.mark.asyncio
async def test_another_organizations_account_is_accepted_and_bound():
    claims = await identity.verify_oidc_token(token(), config())
    assert claims["email"] == "teacher@school.example"          # from the directory-owned UPN
    assert claims["subject_binding"] == f"entra:{SCHOOL}:{OID}"


@pytest.mark.asyncio
async def test_the_issuer_must_name_the_tokens_own_tenant():
    with pytest.raises(HTTPException) as e:
        await identity.verify_oidc_token(token(iss=TEMPLATE.replace("{tenantid}", TOWN)), config())
    assert e.value.detail == "Invalid token issuer"
    with pytest.raises(HTTPException):
        await identity.verify_oidc_token(token(tid="not-a-guid", iss=TEMPLATE.replace("{tenantid}", "not-a-guid")), config())


@pytest.mark.asyncio
async def test_an_unverified_email_claim_cannot_choose_the_staff_account():
    # Any tenant's admin can set a user's mail attribute to a town address.
    claims = await identity.verify_oidc_token(token(email="clerk@town.example"), config())
    assert claims["email"] == "teacher@school.example"
    claims = await identity.verify_oidc_token(token(email="t@school.example", xms_edov=True), config())
    assert claims["email"] == "t@school.example"


@pytest.mark.asyncio
async def test_personal_accounts_and_unlisted_organizations_are_refused():
    with pytest.raises(HTTPException) as e:
        await identity.verify_oidc_token(token(tid=identity.MSA_CONSUMER_TENANT), config())
    assert e.value.status_code == 403
    assert (await identity.verify_oidc_token(token(tid=TOWN), config(allowed=[TOWN])))["tid"] == TOWN
    with pytest.raises(HTTPException) as e:
        await identity.verify_oidc_token(token(tid=SCHOOL), config(allowed=[TOWN]))
    assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_a_single_tenant_setup_is_unchanged():
    single = {"provider": "entra", "issuer_base": "x", "client_id": CLIENT_ID}

    async def _meta(cfg):
        return {"issuer": TEMPLATE.replace("{tenantid}", TOWN), "jwks_uri": "https://k"}
    identity.get_oidc_metadata, saved = _meta, identity.get_oidc_metadata
    try:
        claims = await identity.verify_oidc_token(token(tid=TOWN, email="clerk@town.example"), single)
        assert claims["email"] == "clerk@town.example" and "subject_binding" not in claims
        with pytest.raises(HTTPException):
            await identity.verify_oidc_token(token(tid=SCHOOL), single)
    finally:
        identity.get_oidc_metadata = saved


@pytest.mark.asyncio
async def test_resolve_marks_organizations_as_multi_tenant(monkeypatch):
    from app.services import secret_manager
    values = {"IDENTITY_PROVIDER": "entra", "ENTRA_TENANT_ID": "organizations", "ENTRA_CLIENT_ID": "c",
              "ENTRA_CLIENT_SECRET": "s", "ENTRA_ALLOWED_TENANTS": f" {TOWN.upper()} , {SCHOOL}"}

    async def _get(name):
        return values.get(name)
    monkeypatch.setattr(secret_manager, "get_secret", _get)
    cfg = await identity.resolve_identity_config()
    assert cfg["multi_tenant"] and cfg["allowed_tenants"] == {TOWN, SCHOOL}
    values["ENTRA_TENANT_ID"] = TOWN
    assert not (await identity.resolve_identity_config())["multi_tenant"]


@pytest.mark.asyncio
async def test_an_expired_sign_in_link_lands_on_the_sign_in_page(monkeypatch):
    """The browser arrives at the callback straight from Microsoft; a JSON body
    there is all a person would see."""
    from types import SimpleNamespace
    from app.api import auth
    from app.services import login_state

    async def _consume(state):
        return None
    monkeypatch.setattr(login_state, "consume", _consume)
    resp = await auth.auth0_callback(SimpleNamespace(client=None, headers={}, cookies={}), state="old", code="c",
                                     error=None, error_description=None, db=None)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/login?error=")
