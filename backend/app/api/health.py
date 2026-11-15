"""
System Health Check API

Tests all integrations and provides detailed status for:
- Auth0 SSO
- Key management for PII encryption (Google Cloud KMS, Azure Key Vault, AWS KMS,
  or the application key)
- The configured secret store (Google Secret Manager, Azure Key Vault, AWS
  Secrets Manager, or the encrypted database)
- Vertex AI (Gemini)
- Translation API
- Database
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text, select, Integer
from typing import Dict, Any, Optional
import os

from app.db.session import get_db
from app.core.auth import get_current_admin
from app.models import SystemSecret
from app.core.encryption import decrypt_safe

router = APIRouter()


@router.get("/proactive")
async def proactive_health(
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_admin),
):
    """Leading-indicator health for admins: per-check status, values, and the
    suggested action — shown alongside the restart/diagnose runbooks. Admin-only."""
    from app.services.proactive_health import evaluate
    return await evaluate(db)


async def get_config_value(db: AsyncSession, key_name: str, env_name: Optional[str] = None) -> Optional[str]:
    """
    Get a configuration value from environment variable OR database secret.
    Prioritizes env var if set, falls back to database.
    """
    # Check environment variable first
    env_key = env_name or key_name
    env_value = os.getenv(env_key)
    if env_value:
        return env_value
    
    # Fallback to database secret
    try:
        result = await db.execute(
            select(SystemSecret).where(SystemSecret.key_name == key_name)
        )
        secret = result.scalar_one_or_none()
        if secret and secret.is_configured and secret.key_value:
            return decrypt_safe(secret.key_value)
    except Exception:
        pass  # Database secret not available, return None
    
    return None


async def check_database(db: AsyncSession) -> Dict[str, Any]:
    """Test database connectivity"""
    try:
        await db.execute(text("SELECT 1"))
        return {
            "status": "healthy",
            "message": "Database connection successful"
        }
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Database health check failed: {e}")
        return {
            "status": "error",
            "message": "Database connection failed"
        }


async def check_auth0(db: AsyncSession) -> Dict[str, Any]:
    """The configured staff sign-in provider (Auth0, Entra, Okta or OIDC)."""
    from app.services.auth0_service import Auth0Service
    
    try:
        status_info = await Auth0Service.check_status(db)
        return status_info
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Auth0 health check failed: {e}")
        return {
            "status": "error",
            "message": "Sign-in provider check failed"
        }



# Names kept provider-neutral on purpose. These used to be check_google_kms and
# "Test Google Secret Manager", and both were written as a list of Google
# config variables to look for -- so a town running Azure Key Vault or AWS KMS,
# with envelope encryption working perfectly, saw "GCP project not configured"
# on its health dashboard. A health check that reports a false problem on a
# supported configuration is worse than not having one.
#
# Both now test the thing itself rather than the shape of somebody's config:
# the KMS check does a real encrypt/decrypt round trip and reports which key
# manager actually wrapped the data key, and the store check asks the same
# reachability question the migration gates on.

async def check_running_code_is_current(db: AsyncSession) -> Dict[str, Any]:
    """Whether this process is running the source that is on disk.

    A deployment that updates files without restarting leaves the two
    disagreeing, and nothing else notices: the API keeps serving what it loaded,
    reports its own schema check against a source tree it no longer has, and
    goes on emailing alerts fixed days earlier. Every symptom points somewhere
    other than the cause. See deployment_freshness.
    """
    from datetime import timedelta

    from app.services import deployment_freshness as fresh

    stale, drift = fresh.staleness()
    if not stale:
        return {"status": "ok", "message": "Running the installed version."}
    ago = str(timedelta(seconds=int(drift))).split(".")[0]
    return {
        "status": "warning",
        "message": (
            f"A newer version was installed {ago} after the app last started. "
            f"Restart the app (backend and worker) to use it. Until then, the "
            f"previous version keeps running."
        ),
    }


async def check_credential_expiry(db: AsyncSession) -> Dict[str, Any]:
    """Credentials with a date on them that nobody will be reminded about.

    Entra caps a client secret at 24 months and says nothing when one lapses:
    the vault stops answering and PII stops decrypting, which reads as a bug
    rather than a date. This is the reminder, and it only speaks when the town
    recorded a date -- a managed identity has no secret and gets silence.
    """
    from app.services.credential_checks import EXPIRING_CREDENTIALS
    from app.services.credential_expiry import check_expiry

    issues = []
    for key, label in EXPIRING_CREDENTIALS.items():
        status = check_expiry(await get_config_value(db, key), label=label)
        if status is not None and status.severity != "info":
            issues.append({"key": key, "severity": status.severity,
                           "message": status.message})
    if not issues:
        return {"status": "ok", "message": "No credential is near its expiry date."}
    worst = "error" if any(i["severity"] == "error" for i in issues) else "warning"
    return {"status": worst, "message": issues[0]["message"], "issues": issues}


# Names an admin recognizes, for the provider ids stored in settings.
_KMS_LABELS = {"google": "Google Cloud KMS", "azure": "Azure Key Vault", "aws": "AWS KMS"}


async def check_kms(db: AsyncSession) -> Dict[str, Any]:
    """The round trip below, plus how often submissions fell back to the local key.

    encrypt_pii falls back to the local Fernet key rather than fail a
    submission, so a KMS that was down for an hour leaves no other trace.
    The count is this process's, since it started.
    """
    from app.core.encryption import pii_fallback_count
    fallbacks = pii_fallback_count()
    result = await _check_kms_round_trip(db)
    if fallbacks and result.get("status") != "error":
        result["pii_fallbacks"] = fallbacks
        if result.get("status") == "healthy":
            result["status"] = "fallback"
        result["message"] = (f"{result.get('message', '')} PII fell back to the local key "
                             f"{fallbacks} time{'s' if fallbacks != 1 else ''} since this "
                             f"server started.").strip()
    return result


async def _check_kms_round_trip(db: AsyncSession) -> Dict[str, Any]:
    """Round-trip PII encryption and report which key manager did the wrapping.

    The selected provider is not the answer; what wrapped the key is. Those
    differ in exactly the case worth surfacing -- a KMS chosen but unreachable
    falls back to the application key silently, and this is where that shows.
    """
    try:
        from app.core.encryption import encrypt_pii, decrypt_pii, PII_V2_PREFIX, _kms_provider
        from app.core import pii_crypto

        selected = _kms_provider()

        test_data = "health_check_test@example.com"
        encrypted = encrypt_pii(test_data)
        if decrypt_pii(encrypted) != test_data:
            return {
                "status": "error",
                "message": "The encryption check failed: test data did not decrypt back to the original.",
                "selected_provider": selected,
            }

        if encrypted.startswith(PII_V2_PREFIX):
            backend = pii_crypto.active_backend()
        elif encrypted.startswith("kms:"):
            backend = "google"
        elif encrypted.startswith("akv:"):
            backend = "azure"
        else:
            backend = "local"

        label = {"google": "Google Cloud KMS", "azure": "Azure Key Vault",
                 "aws": "AWS KMS"}.get(backend)

        details: Dict[str, Any] = {
            "kms_backend": backend,
            "selected_provider": selected,
            "test_passed": True,
        }
        # Only the fields that mean something for the backend in use. Reporting
        # a key ring to a town on AWS is how the Google shape leaked out before.
        if backend == "google":
            details["project"] = await get_config_value(db, "GOOGLE_CLOUD_PROJECT")
            details["key_ring"] = await get_config_value(db, "KMS_KEY_RING")
            details["key_name"] = await get_config_value(db, "KMS_KEY_ID")
            details["location"] = await get_config_value(db, "KMS_LOCATION") or "us-central1"
        elif backend == "azure":
            details["vault"] = await get_config_value(db, "AZURE_KEYVAULT_URL")
            details["key_name"] = await get_config_value(db, "AZURE_KEYVAULT_KEY")
        elif backend == "aws":
            details["key_name"] = await get_config_value(db, "AWS_KMS_KEY_ID")
            details["region"] = await get_config_value(db, "AWS_REGION")

        if label:
            return {"status": "healthy",
                    "message": f"Resident data encryption is working, protected by {label}.",
                    **details}

        # Local wrapping. Expected on a self-hosted install with no cloud
        # account, and a real warning when a KMS was selected and is not being
        # used -- which is silent everywhere else.
        if selected in ("google", "azure", "aws"):
            return {
                "status": "fallback",
                "message": (
                    f"Resident data is encrypted, but with this server's own key. The "
                    f"selected key service ({_KMS_LABELS.get(selected, selected)}) is not "
                    f"reachable, so it is not being used."
                ),
                **details,
            }
        return {
            "status": "fallback",
            "message": "Resident data is encrypted with this server's own key. No cloud key service is set up.",
            **details,
        }

    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"KMS health check failed: {e}")
        return {"status": "error", "message": "The encryption key check could not run. The server log has the details."}


async def check_secret_manager(db: AsyncSession) -> Dict[str, Any]:
    """Whether the configured secret store -- whichever one -- can be reached."""
    try:
        from app.services.secret_manager import _secrets_provider
        from app.services.storage_maintenance import store_reachable

        provider = _secrets_provider()
        if not provider:
            # A town that has not been asked yet. Reported rather than guessed:
            # this used to answer "Google Secret Manager accessible" about a
            # store nobody had chosen, which is the confident wrong answer the
            # setup gate exists to stop.
            return {
                "status": "not_configured",
                "store": None,
                "message": (
                    "No secret store has been chosen, so no credential can be saved. "
                    "Pick one in Setup & Integrations — the encrypted database is one "
                    "of the answers."
                ),
            }
        if provider == "database":
            # Chosen, working, and nothing to migrate. Not "not_configured":
            # the encrypted database is a supported store and this town said so.
            return {
                "status": "healthy",
                "store": "database",
                "message": (
                    "Credentials are encrypted in this deployment's own database, as "
                    "chosen. Anything that can read a database backup can read them, "
                    "so keep backups where the town keeps its other secrets."
                ),
            }

        label = {"azure": "Azure Key Vault", "aws": "AWS Secrets Manager",
                 "google": "Google Secret Manager"}.get(provider, "The external secret store")

        if store_reachable():
            details: Dict[str, Any] = {"status": "healthy", "store": provider,
                                       "message": f"{label} accessible"}
            if provider == "google":
                details["project"] = await get_config_value(db, "GOOGLE_CLOUD_PROJECT")
            elif provider == "azure":
                details["vault"] = await get_config_value(db, "AZURE_KEYVAULT_URL")
            elif provider == "aws":
                details["region"] = await get_config_value(db, "AWS_REGION")
            return details

        # Not an error. The encrypted database is a supported store, and this is
        # the normal state of a small self-hosted install.
        return {
            "status": "not_configured",
            "store": provider,
            "message": (
                f"{label} is not reachable — secrets are held in the encrypted "
                f"database. They move across on their own once it is configured."
            ),
        }

    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Secret store health check failed: {e}")
        return {"status": "error", "message": "Secret store check failed"}


async def check_vertex_ai(db: AsyncSession) -> Dict[str, Any]:
    """The configured AI provider, whichever it is.

    Still keyed "vertex_ai" in the results for the dashboard, but it used to
    check Google whatever the town had chosen -- a town on Azure OpenAI or
    Bedrock was told "GCP project not configured" while AI worked, and a
    Vertex town whose key had gone was told "configured". This asks the same
    registry triage and the chat assistants use.
    """
    try:
        from app.services import capability_switches
        from app.services.ai.registry import AI_CATALOG, AI_PROVIDER_KEY, get_ai_provider
        from app.services.secret_manager import get_secret

        selected = ((await get_secret(AI_PROVIDER_KEY)) or "vertex").strip().lower()
        name = AI_CATALOG.get(selected, {}).get("name", selected)
        if not await capability_switches.enabled("ai"):
            return {"status": "disabled", "provider": selected, "provider_name": name,
                    "message": "AI is switched off, as configured."}
        provider = await get_ai_provider(db)
        if not provider:
            return {"status": "not_configured", "provider": selected, "provider_name": name,
                    "message": f"{name} is selected but its credentials are incomplete (Admin Console → Setup & Integrations)."}
        # No live call: it costs money on every health refresh. The AI card's
        # Save & Test makes the real call.
        return {"status": "configured", "provider": selected, "provider_name": name,
                "model": provider.model,
                "message": f"{name} configured (not called here, to avoid the cost; use Save & Test)."}
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"AI health check failed: {e}")
        return {"status": "error", "message": "AI provider check failed"}


async def check_translation_api(db: AsyncSession) -> Dict[str, Any]:
    """The configured translation provider.

    It used to check GOOGLE_MAPS_API_KEY -- a maps credential -- so a town
    translating with Azure or AWS was reported unconfigured, and one with only
    a maps key was reported able to translate.
    """
    try:
        from app.services import capability_switches
        from app.services.secret_manager import get_secret
        from app.services.translation_providers import (
            TRANSLATION_CATALOG, TRANSLATION_PROVIDER_KEY, get_translation_provider,
        )

        selected = ((await get_secret(TRANSLATION_PROVIDER_KEY)) or "google").strip().lower()
        name = TRANSLATION_CATALOG.get(selected, {}).get("name", selected)
        if selected in ("none", "off", "disabled") or not await capability_switches.enabled("translation"):
            return {"status": "disabled", "provider": selected,
                    "message": "Translation is switched off, as configured."}
        if not await get_translation_provider():
            return {"status": "not_configured", "provider": selected, "provider_name": name,
                    "message": f"{name} is selected but its credentials are incomplete (Admin Console → Setup & Integrations)."}
        return {"status": "configured", "provider": selected, "provider_name": name,
                "message": f"{name} configured (not called here, to avoid the cost; use Save & Test)."}
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"Translation health check failed: {e}")
        return {"status": "error", "message": "Translation check failed"}


async def check_gcp_auth(db: AsyncSession) -> Dict[str, Any]:
    """Test GCP authentication status using encrypted service account key"""
    try:
        # Check if there's an encrypted service account key
        result = await db.execute(
            select(SystemSecret).where(SystemSecret.key_name == "GCP_SERVICE_ACCOUNT_JSON")
        )
        sa_secret = result.scalar_one_or_none()
        
        if sa_secret and sa_secret.is_configured:
            return {
                "status": "healthy",
                "message": "GCP service account configured (encrypted)",
                "storage": "Fernet encrypted in database"
            }
        
        return {
            "status": "not_configured",
            "message": "Not configured — upload GCP service account to enable"
        }
        
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"GCP auth check failed: {e}")
        return {
            "status": "error",
            "message": "GCP auth check failed"
        }

# Only the database is truly critical — without it nothing works, so a failure
# there is loud (overall "critical"). Everything else is an *optional* provider:
# if it's down the app keeps working and simply skips that feature (AI triage,
# translation, external secret store, etc.), surfaced as a non-blocking warning
# in the admin console. (PII encryption fails loud separately, at write time,
# when REQUIRE_KMS is set — see app/core/pii_crypto.py.)
CRITICAL_CHECKS = {"database"}
_OK_STATUSES = {"healthy", "configured", "disabled", "fallback"}


def classify_health(results: dict) -> dict:
    """Split check results into non-blocking warnings (optional providers that
    are down — the app still works) vs critical failures (a core dependency is
    down). Pure function so the policy is unit-testable."""
    for name, res in results.items():
        res["critical"] = name in CRITICAL_CHECKS

    critical_failures = [
        {"check": n, **results[n]}
        for n in CRITICAL_CHECKS
        if n in results and results[n].get("status") not in _OK_STATUSES
    ]
    warnings = [
        {"check": n, "detail": res.get("detail") or res.get("message") or res.get("status")}
        for n, res in results.items()
        if n not in CRITICAL_CHECKS and res.get("status") not in _OK_STATUSES
    ]

    if critical_failures:
        overall = "critical"      # loud: a core dependency is down
    elif warnings:
        overall = "degraded"      # optional provider(s) skipped, app still works
    else:
        overall = "healthy"

    return {
        "overall_status": overall,
        "checks": results,
        "warnings": warnings,
        "critical_failures": critical_failures,
    }


@router.get("/")
async def health_check(
    db: AsyncSession = Depends(get_db),
    _: Any = Depends(get_current_admin)
):
    """
    Comprehensive health check of all system integrations.
    
    Admin only endpoint.
    """
    
    # Run all checks
    results = {
        "database": await check_database(db),
        "auth0": await check_auth0(db),
        "gcp_auth": await check_gcp_auth(db),
        # Renamed from google_kms / google_secret_manager. The old keys named a
        # vendor for a slot that has four options, and the dashboard rendered
        # them under Google headings whatever the town was actually running.
        # Not aliased alongside the new keys: classify_health derives the
        # overall status from this dict, so a duplicated entry would weight
        # these two checks twice.
        "running_code": await check_running_code_is_current(db),
        "credential_expiry": await check_credential_expiry(db),
        "kms": await check_kms(db),
        "secret_store": await check_secret_manager(db),
        "vertex_ai": await check_vertex_ai(db),
        "translation_api": await check_translation_api(db)
    }

    classified = classify_health(results)
    return {**classified, "timestamp": __import__("datetime").datetime.now().isoformat()}


@router.get("/quick")
async def quick_health_check(db: AsyncSession = Depends(get_db)):
    """
    Quick health check for monitoring (no auth required).

    Carries the build/migration stamp so the
    orchestrator can gate canary rollouts on version + DB-revision
    compatibility. Fields are null when the deployment doesn't set them.
    """
    from app.core.config import get_settings

    settings = get_settings()
    db_revision = None
    try:
        result = await db.execute(text("SELECT version_num FROM alembic_version"))
        db_revision = result.scalar_one_or_none()
    except Exception:
        pass  # no alembic_version table (fresh or non-migrated DB)

    return {
        "status": "ok",
        "version": settings.app_version,
        "git_sha": settings.git_sha,
        "db_revision": db_revision,
        "min_db_revision": settings.min_db_revision,
        "timestamp": __import__("datetime").datetime.now().isoformat()
    }


@router.get("/version")
async def version_info(db: AsyncSession = Depends(get_db)):
    """Build + schema version stamp for the orchestrator/control plane.

    Metadata only (no resident data) — the panel polls this fleet-wide to
    detect version drift and gate canary rollouts on DB-migration compatibility.
    """
    from app.core.config import get_settings
    from sqlalchemy import text
    settings = get_settings()
    db_revision = None
    try:
        db_revision = (await db.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))).scalar()
    except Exception:
        db_revision = None  # alembic table absent (fresh DB) — panel treats as unmigrated
    return {
        "version": settings.app_version,
        "git_sha": settings.git_sha,
        "app_name": settings.app_name,
        "managed_mode": settings.managed_mode,
        "db_revision": db_revision,
    }


# ==================== UPTIME MONITORING ====================

from datetime import datetime, timedelta, timezone
from sqlalchemy import desc
from app.models import UptimeRecord


@router.get("/uptime/history")
async def get_uptime_history(
    db: AsyncSession = Depends(get_db),
    _: Any = Depends(get_current_admin),
    hours: int = 24
):
    """
    Get uptime history for all services over the specified time period.
    
    Args:
        hours: Number of hours to look back (default 24, max 168 = 7 days)
    """
    hours = min(hours, 168)  # Cap at 7 days
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    
    result = await db.execute(
        select(UptimeRecord)
        .where(UptimeRecord.checked_at >= since)
        .order_by(desc(UptimeRecord.checked_at))
    )
    records = result.scalars().all()
    
    # Group by service
    history = {}
    for record in records:
        if record.service_name not in history:
            history[record.service_name] = []
        history[record.service_name].append({
            "status": record.status,
            "response_time_ms": record.response_time_ms,
            "error": record.error_message,
            "checked_at": record.checked_at.isoformat() if record.checked_at else None
        })
    
    return {
        "period_hours": hours,
        "since": since.isoformat(),
        "services": history
    }


@router.get("/uptime/stats")
async def get_uptime_stats(
    db: AsyncSession = Depends(get_db),
    _: Any = Depends(get_current_admin)
):
    """
    Get aggregated uptime statistics (24h, 7d, 30d percentages).
    """
    from sqlalchemy import func as sql_func

    from app.services.uptime import describe, summarise

    stats = {}
    periods = {"24h": 24, "7d": 168, "30d": 720}
    
    for period_name, hours in periods.items():
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        
        # Get total checks and healthy checks per service
        result = await db.execute(
            select(
                UptimeRecord.service_name,
                sql_func.count(UptimeRecord.id).label("total"),
                sql_func.sum(
                    sql_func.cast(UptimeRecord.status == "healthy", Integer)
                ).label("healthy_count")
            )
            .where(UptimeRecord.checked_at >= since)
            .group_by(UptimeRecord.service_name)
        )
        rows = result.all()
        
        for service_name, total, healthy_count in rows:
            if service_name not in stats:
                stats[service_name] = {}
            # Denominator is time, not rows.
            #
            # The sampler runs inside the backend, so a backend outage produces
            # no rows rather than rows saying "down" -- and healthy/total over
            # the rows that exist returns a *higher* figure the worse the
            # outage was. Twelve samples in a day is about an hour of uptime and
            # the old arithmetic called it 100%.
            summary = summarise(total=total, healthy=healthy_count or 0, hours=hours)
            summary["summary"] = describe(summary)
            stats[service_name][period_name] = summary
    
    return {"services": stats}


async def record_uptime_check(
    db: AsyncSession,
    service_name: str,
    status: str,
    response_time_ms: Optional[int] = None,
    error_message: Optional[str] = None
):
    """
    Record a health check result for a service.
    Called internally after health checks.
    """
    record = UptimeRecord(
        service_name=service_name,
        status=status,
        response_time_ms=response_time_ms,
        error_message=error_message[:500] if error_message else None
    )
    db.add(record)
    await db.commit()


@router.post("/uptime/check-now")
async def trigger_uptime_check(
    db: AsyncSession = Depends(get_db),
    _: Any = Depends(get_current_admin)
):
    """
    Manually trigger an uptime check for all services and record results.
    """
    import time
    
    # Matches the background sampler exactly -- see the note in main.py. When
    # these two lists differed, pressing "Check now" wrote series the sampler
    # never maintained, so they aged out of the graph on their own.
    services_to_check = [
        ("database", check_database),
    ]
    
    from app.services.uptime import uptime_status

    results = {}
    for service_name, check_func in services_to_check:
        start = time.time()
        try:
            check_result = await check_func(db)
            response_time = int((time.time() - start) * 1000)
            status = uptime_status(check_result["status"])
            error = None if status == "healthy" else check_result.get("message")
        except Exception as e:
            response_time = int((time.time() - start) * 1000)
            status = "down"
            error = str(e)
        
        await record_uptime_check(db, service_name, status, response_time, error)
        results[service_name] = {"status": status, "response_time_ms": response_time}
    
    return {"checked": len(results), "results": results}
