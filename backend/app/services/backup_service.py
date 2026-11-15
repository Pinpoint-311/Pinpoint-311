"""
Database Backup Service

Provides automated encrypted backups to S3-compatible object storage.
Supports Oracle Cloud Object Storage, AWS S3, and other S3-compatible services.
"""

import os
import re
import logging
import tempfile
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
from urllib.parse import urlparse
import boto3
from botocore.config import Config as BotoConfig

logger = logging.getLogger(__name__)

# Backup file naming convention: backup_YYYYMMDD_HHMMSS.sql.gpg
BACKUP_PREFIX = "db_backup_"
BACKUP_EXTENSION = ".sql.gpg"

# Whether this process has already said that backups are not configured. See
# `get_backup_config` for why it is a latch and not a plain warning.
_CONFIG_INCOMPLETE_LOGGED = False


async def get_backup_config() -> Optional[Dict[str, str]]:
    """Get backup configuration from Secret Manager."""
    global _CONFIG_INCOMPLETE_LOGGED
    try:
        from app.services.secret_manager import get_secret
        
        # Get all backup-related secrets from Secret Manager
        config = {}
        secret_keys = [
            "BACKUP_S3_ENDPOINT",
            "BACKUP_S3_BUCKET",
            "BACKUP_S3_ACCESS_KEY",
            "BACKUP_S3_SECRET_KEY",
            "BACKUP_ENCRYPTION_KEY",
            "BACKUP_S3_REGION"
        ]
        
        for key in secret_keys:
            value = await get_secret(key)
            if value:
                config[key] = value
        
        # Check required keys
        required = ["BACKUP_S3_BUCKET", "BACKUP_S3_ACCESS_KEY", "BACKUP_S3_SECRET_KEY", "BACKUP_ENCRYPTION_KEY"]
        if not all(k in config for k in required):
            # Once per process. This is read on every backup-adjacent path,
            # including the health check that runs every fifteen minutes, so a
            # deployment that has not set up off-site backups was filling its
            # log with a line that never changed and never would -- which is
            # how a log stops being read.
            #
            # Nothing is lost by demoting it: "no backups configured" already
            # reaches the admin as a warning on the health card
            # (proactive_health._backup_age_check, key "backup"), which is
            # where a persistent *state* belongs. A log line is for the first
            # time a process notices, and for that it is still a warning.
            if _CONFIG_INCOMPLETE_LOGGED:
                logger.debug("Backup configuration incomplete - missing required secrets")
            else:
                logger.warning("Backup configuration incomplete - missing required secrets")
                _CONFIG_INCOMPLETE_LOGGED = True
            return None

        # Configured now, so a later un-configuration is news again.
        _CONFIG_INCOMPLETE_LOGGED = False
        return config
    except Exception as e:
        logger.error(f"Failed to get backup config: {e}")
        return None



def normalize_endpoint(endpoint: Optional[str]) -> Optional[str]:
    """An endpoint URL boto3 accepts.

    Providers show the endpoint as a bare host (Backblaze B2's
    "s3.us-east-005.backblazeb2.com", for example), and boto3 rejects that
    with "Invalid endpoint" -- so every backup failed for a correctly copied
    setting. Add https:// when no scheme was given.
    """
    value = (endpoint or "").strip().rstrip("/")
    if not value:
        return None
    if "://" not in value:
        value = "https://" + value
    return value


_BACKBLAZE_HOST = re.compile(r"^s3\.([a-z0-9-]+)\.backblazeb2\.com$", re.I)
# NAMESPACE.compat.objectstorage.REGION.oraclecloud.com
_ORACLE_HOST = re.compile(r"\.compat\.objectstorage\.([a-z0-9-]+)\.oraclecloud\.com$", re.I)


_STORAGE_NAMES = (
    ("backblazeb2.com", "Backblaze B2"),
    ("wasabisys.com", "Wasabi"),
    ("oraclecloud.com", "Oracle Object Storage"),
    ("r2.cloudflarestorage.com", "Cloudflare R2"),
    ("digitaloceanspaces.com", "DigitalOcean Spaces"),
    ("amazonaws.com", "Amazon S3"),
)


def storage_provider_name(endpoint: Optional[str]) -> str:
    """Who stores the backups, for the setup card: "Backblaze B2", or the host."""
    url = normalize_endpoint(endpoint)
    if not url:
        return "Amazon S3"
    host = (urlparse(url).hostname or "").lower()
    for suffix, name in _STORAGE_NAMES:
        if host == suffix or host.endswith("." + suffix):
            return name
    return host or "S3-compatible storage"


def resolve_region(endpoint: Optional[str], region: Optional[str]) -> Optional[str]:
    """The region to sign with when the Region box may be blank.

    A blank region used to fall back to us-ashburn-1, an Oracle region, which
    AWS S3 rejects for every bucket. Instead: a Backblaze endpoint names its
    region in the host; no endpoint means AWS, where us-east-1 is the default;
    anything else is left to boto3.
    """
    value = (region or "").strip()
    if value:
        return value
    if not endpoint:
        return "us-east-1"
    host = urlparse(endpoint).hostname or ""
    match = _BACKBLAZE_HOST.match(host) or _ORACLE_HOST.search(host)
    if match:
        return match.group(1).lower()
    return None


def get_s3_client(config: Dict[str, str]):
    """Create S3 client from config."""
    endpoint = normalize_endpoint(config.get("BACKUP_S3_ENDPOINT"))
    region = resolve_region(endpoint, config.get("BACKUP_S3_REGION"))
    
    client_config = BotoConfig(
        signature_version='s3v4',
        retries={'max_attempts': 3}
    )
    
    return boto3.client(
        's3',
        endpoint_url=endpoint if endpoint else None,
        aws_access_key_id=config["BACKUP_S3_ACCESS_KEY"],
        aws_secret_access_key=config["BACKUP_S3_SECRET_KEY"],
        region_name=region,
        config=client_config
    )


def create_database_dump(output_path: str) -> bool:
    """Create a PostgreSQL dump file."""
    try:
        # Get database connection from environment
        db_url = os.environ.get("DATABASE_URL", "")
        
        # Parse connection string: postgresql+asyncpg://user:pass@host/dbname
        # Convert to pg_dump format
        if "postgresql" in db_url:
            # Password via PGPASSWORD, not argv (see app/db/pg_cli).
            from app.db.pg_cli import libpq_target, scrub
            clean_url, env, password = libpq_target(db_url)
            
            # Run pg_dump
            result = subprocess.run(
                ["pg_dump", "-Fc", "-f", output_path, clean_url],
                capture_output=True,
                text=True,
                env=env,
                timeout=600  # 10 minute timeout
            )
            
            if result.returncode != 0:
                logger.error(f"pg_dump failed: {scrub(result.stderr, password)[:500]}")
                return False
            
            logger.info(f"Database dump created: {output_path}")
            return True
        else:
            logger.error("Invalid database URL format")
            return False
            
    except subprocess.TimeoutExpired:
        logger.error("pg_dump timed out after 10 minutes")
        return False
    except Exception as e:
        logger.error(f"Failed to create database dump: {e}")
        return False


def encrypt_file(input_path: str, output_path: str, passphrase: str) -> bool:
    """Encrypt a file using GPG symmetric encryption."""
    try:
        # Use gpg for symmetric encryption
        # The passphrase goes in on stdin, not the command line, where any
        # process on the host could read it from the process list.
        result = subprocess.run(
            [
                "gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
                "--passphrase-fd", "0",
                "--symmetric", "--cipher-algo", "AES256",
                "--output", output_path,
                input_path
            ],
            input=passphrase,
            capture_output=True,
            text=True,
            timeout=300  # 5 minute timeout
        )
        
        if result.returncode != 0:
            logger.error(f"GPG encryption failed: {result.stderr}")
            return False
        
        logger.info(f"File encrypted: {output_path}")
        return True
        
    except subprocess.TimeoutExpired:
        logger.error("GPG encryption timed out")
        return False
    except FileNotFoundError:
        logger.error("GPG not found - please install gnupg")
        return False
    except Exception as e:
        logger.error(f"Encryption failed: {e}")
        return False


def decrypt_file(input_path: str, output_path: str, passphrase: str) -> bool:
    """Decrypt a GPG-encrypted file."""
    try:
        result = subprocess.run(
            [
                "gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
                "--passphrase-fd", "0",
                "--decrypt",
                "--output", output_path,
                input_path
            ],
            input=passphrase,
            capture_output=True,
            text=True,
            timeout=300
        )
        
        if result.returncode != 0:
            logger.error(f"GPG decryption failed: {result.stderr}")
            return False
        
        logger.info(f"File decrypted: {output_path}")
        return True
        
    except Exception as e:
        logger.error(f"Decryption failed: {e}")
        return False


HEALTH_KEY = "backups"


async def record_backup_health(ok: bool, detail: str) -> None:
    """Keep the evidence that backups work (or don't) where the setup page and
    the health dashboard read it. Both a Test and every real backup write it,
    so a nightly failure shows up rather than only being in a worker log.
    Never raises."""
    try:
        from app.db.session import SessionLocal
        from app.services import connector_health
        async with SessionLocal() as db:
            if ok:
                await connector_health.record_success(db, HEALTH_KEY, detail=detail)
            else:
                await connector_health.record_failure(db, HEALTH_KEY, detail)
    except Exception as exc:
        logger.warning("could not record backup health: %s", exc)


async def create_backup() -> Dict[str, Any]:
    """Run one backup and record how it went. See _create_backup."""
    result = await _create_backup()
    if result.get("status") == "success":
        kb = max(1, round((result.get("size_bytes") or 0) / 1024))
        await record_backup_health(True, f"Backed up {result.get('backup_name')} ({kb} KB, encrypted).")
    elif result.get("status") == "error" and "not configured" not in (result.get("message") or ""):
        await record_backup_health(False, f"Backup failed: {result.get('message', 'unknown error')}")
    return result


async def _create_backup() -> Dict[str, Any]:
    """
    Create a new database backup.
    
    1. Creates pg_dump
    2. Encrypts with GPG
    3. Uploads to S3
    4. Cleans up temp files
    
    Returns dict with status and backup details.
    """
    config = await get_backup_config()
    if not config:
        return {"status": "error", "message": "Backup not configured - add S3 credentials in Admin Console → Secrets"}
    
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_name = f"{BACKUP_PREFIX}{timestamp}{BACKUP_EXTENSION}"
    
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            dump_path = os.path.join(tmpdir, "backup.sql")
            encrypted_path = os.path.join(tmpdir, backup_name)
            
            # Step 1: Create database dump
            logger.info("Creating database dump...")
            if not create_database_dump(dump_path):
                return {"status": "error", "message": "Failed to create database dump"}
            
            dump_size = os.path.getsize(dump_path)
            
            # Step 2: Encrypt the dump
            logger.info("Encrypting backup...")
            if not encrypt_file(dump_path, encrypted_path, config["BACKUP_ENCRYPTION_KEY"]):
                return {"status": "error", "message": "Failed to encrypt backup"}
            
            encrypted_size = os.path.getsize(encrypted_path)
            
            # Step 3: Upload to S3
            logger.info(f"Uploading to S3: {backup_name}...")
            s3 = get_s3_client(config)
            
            with open(encrypted_path, 'rb') as f:
                s3.upload_fileobj(
                    f,
                    config["BACKUP_S3_BUCKET"],
                    backup_name,
                    ExtraArgs={
                        'ContentType': 'application/octet-stream',
                        'Metadata': {
                            'unencrypted-size': str(dump_size),
                            'created-at': datetime.now(timezone.utc).isoformat()
                        }
                    }
                )
            
            logger.info(f"Backup uploaded successfully: {backup_name}")
            
            return {
                "status": "success",
                "backup_name": backup_name,
                "size_bytes": encrypted_size,
                "unencrypted_size_bytes": dump_size,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "bucket": config["BACKUP_S3_BUCKET"]
            }
            
    except Exception as e:
        logger.error(f"Backup failed: {e}")
        return {"status": "error", "message": str(e)}


def as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Give a naive datetime UTC, leave an aware one alone.

    Every timestamp in this module has to pass through here before it meets
    another one, and that is not a style preference. `strptime` on a backup
    filename returns a NAIVE datetime; `datetime.now(timezone.utc)` is aware;
    subtracting one from the other raises

        TypeError: can't subtract offset-naive and offset-aware datetimes

    which is what happened on every parsed filename. In `list_backups` it threw
    out of the loop into the function's own except, so the call returned
    `{"status": "error", "backups": []}` -- an S3 bucket full of backups
    reported as none. In `cleanup_old_backups` it was caught per-backup, so
    nothing was ever deleted and the retention policy silently did not run. And
    `proactive_health._backup_age_check` had it too, so the one check that
    would have noticed any of this could never fire.

    Naive means UTC here because that is what the filenames are: `backup_db`
    writes them from `datetime.now(timezone.utc)`.
    """
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def parse_backup_timestamp(name: str) -> Optional[datetime]:
    """The UTC datetime encoded in a backup's filename, or None.

    `db_backup_20260127_020000.sql.gpg` -> 2026-01-27 02:00:00+00:00
    """
    try:
        ts_str = name.replace(BACKUP_PREFIX, "").replace(BACKUP_EXTENSION, "")
        return as_utc(datetime.strptime(ts_str, "%Y%m%d_%H%M%S"))
    except Exception:
        return None


async def list_backups() -> Dict[str, Any]:
    """List all available backups from S3."""
    config = await get_backup_config()
    if not config:
        return {"status": "error", "message": "Backup not configured", "backups": []}
    
    try:
        s3 = get_s3_client(config)
        
        response = s3.list_objects_v2(
            Bucket=config["BACKUP_S3_BUCKET"],
            Prefix=BACKUP_PREFIX
        )
        
        backups = []
        for obj in response.get('Contents', []):
            if obj['Key'].endswith(BACKUP_EXTENSION):
                # Parse timestamp from filename
                name = obj['Key']
                created_at = parse_backup_timestamp(name)
                if created_at is None:
                    # S3's LastModified is already aware; as_utc is a no-op on
                    # it and a fix on anything else that turns up here.
                    created_at = as_utc(obj.get('LastModified')) or datetime.now(timezone.utc)

                backups.append({
                    "name": name,
                    "size_bytes": obj['Size'],
                    "created_at": created_at.isoformat(),
                    "age_days": (datetime.now(timezone.utc) - created_at).days,
                })
        
        # Sort by date, newest first
        backups.sort(key=lambda x: x['created_at'], reverse=True)
        
        return {
            "status": "success",
            "count": len(backups),
            "backups": backups
        }
        
    except Exception as e:
        logger.error(f"Failed to list backups: {e}")
        return {"status": "error", "message": str(e), "backups": []}


async def delete_backup(backup_name: str) -> Dict[str, Any]:
    """Delete a specific backup from S3."""
    config = await get_backup_config()
    if not config:
        return {"status": "error", "message": "Backup not configured"}
    
    try:
        s3 = get_s3_client(config)
        from app.core.sanitize import sanitize_path_component, sanitize_for_log
        safe_name = sanitize_path_component(backup_name)
        s3.delete_object(Bucket=config["BACKUP_S3_BUCKET"], Key=safe_name)
        
        logger.info(f"Deleted backup: {sanitize_for_log(safe_name)}")
        return {"status": "success", "deleted": safe_name}
        
    except Exception as e:
        logger.error(f"Failed to delete backup: {e}")
        return {"status": "error", "message": "Failed to delete backup"}


async def cleanup_old_backups(retention_days: int = None) -> Dict[str, Any]:
    """
    Delete backups older than the retention period.
    Uses the town's configured retention period if none is specified.

    With no period configured this deletes nothing rather than picking one. The
    old code fell back to an invented per-state schedule and then, if even that
    failed, to a bare seven years — two guesses at how long a town must be able
    to restore from, both on the destructive side of the decision. Keeping
    backups too long costs storage; deleting them early can cost the town the
    only copy of records it is required to produce.
    """
    config = await get_backup_config()
    if not config:
        return {"status": "error", "message": "Backup not configured"}

    # Get retention days from policy if not specified
    if retention_days is None:
        try:
            from app.db.session import SessionLocal
            from app.services.retention_config import load_retention_config

            async with SessionLocal() as db:
                retention = await load_retention_config(db)

            if not retention.configured:
                logger.info("[Backups] No retention schedule configured (%s) — "
                            "keeping every backup this run", retention.reason)
                return {
                    "status": "skipped",
                    "reason": "retention_unconfigured",
                    "deleted": [],
                    "deleted_count": 0,
                    "message": retention.detail,
                }

            retention_days = retention.retention_days
        except Exception as e:
            # Unreadable settings are not permission to start deleting either.
            logger.warning(f"Could not get retention policy, keeping every backup: {e}")
            return {
                "status": "skipped",
                "reason": "retention_unreadable",
                "deleted": [],
                "deleted_count": 0,
                "message": "Could not read the retention policy, so no backups were removed.",
            }

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    
    try:
        result = await list_backups()
        if result["status"] != "success":
            return result
        
        deleted = []
        for backup in result["backups"]:
            try:
                # `.replace('+00:00', '')` used to strip the offset back off,
                # producing a naive datetime to compare against an aware cutoff
                # -- a TypeError caught by the handler below, on every backup,
                # so the retention sweep deleted nothing and reported success.
                backup_date = as_utc(
                    datetime.fromisoformat(backup["created_at"].replace('Z', '+00:00')))
                if backup_date < cutoff:
                    delete_result = await delete_backup(backup["name"])
                    if delete_result["status"] == "success":
                        deleted.append(backup["name"])
            except Exception as e:
                logger.warning(f"Could not parse date for {backup['name']}: {e}")
        
        return {
            "status": "success",
            "retention_days": retention_days,
            "cutoff_date": cutoff.isoformat(),
            "deleted_count": len(deleted),
            "deleted": deleted
        }
        
    except Exception as e:
        logger.error(f"Cleanup failed: {e}")
        return {"status": "error", "message": str(e)}


async def get_backup_status() -> Dict[str, Any]:
    """Get backup system status including last backup and configuration."""
    config = await get_backup_config()
    
    if not config:
        return {
            "configured": False,
            "message": "Add backup credentials in Admin Console → Secrets",
            "required_secrets": [
                "BACKUP_S3_BUCKET",
                "BACKUP_S3_ACCESS_KEY", 
                "BACKUP_S3_SECRET_KEY",
                "BACKUP_ENCRYPTION_KEY"
            ],
            "optional_secrets": [
                "BACKUP_S3_ENDPOINT",
                "BACKUP_S3_REGION"
            ]
        }
    
    # Get list of backups to find most recent
    backups_result = await list_backups()
    
    last_backup = None
    if backups_result["status"] == "success" and backups_result["backups"]:
        last_backup = backups_result["backups"][0]  # Already sorted newest first
    
    return {
        "configured": True,
        "bucket": config["BACKUP_S3_BUCKET"],
        "endpoint": config.get("BACKUP_S3_ENDPOINT", "AWS S3"),
        "last_backup": last_backup,
        "total_backups": backups_result.get("count", 0),
        "next_scheduled": "Daily at 02:00 UTC"
    }


async def download_backup(backup_name: str, output_path: str) -> bool:
    """Download a backup file from S3."""
    config = await get_backup_config()
    if not config:
        return False
    
    try:
        s3 = get_s3_client(config)
        s3.download_file(
            config["BACKUP_S3_BUCKET"],
            backup_name,
            output_path
        )
        logger.info(f"Downloaded backup: {backup_name}")
        return True
    except Exception as e:
        logger.error(f"Failed to download backup: {e}")
        return False


# pg_restore reports these as errors, but none of them means data is missing:
# a newer pg_dump client writes a SET the older server does not know, and the
# PostGIS image pre-creates its own schemas and extensions. Verified with a real
# restore drill (2026-10-18): every table matched the live database.
_HARMLESS_RESTORE_ERRORS = (
    re.compile(r'unrecognized configuration parameter "transaction_timeout"'),
    re.compile(r'schema "(tiger|tiger_data|topology)" already exists'),
    re.compile(r'extension "[a-z_]+" already exists'),
    re.compile(r'must be owner of extension'),
)


def restore_errors(stderr: str) -> list:
    """The pg_restore errors that matter, i.e. all but the known-harmless ones."""
    errors = [line for line in (stderr or "").splitlines()
              if line.startswith("pg_restore: error:")]
    return [e for e in errors if not any(p.search(e) for p in _HARMLESS_RESTORE_ERRORS)]


def restore_database_dump(dump_path: str) -> bool:
    """Restore a PostgreSQL dump file to the database."""
    try:
        db_url = os.environ.get("DATABASE_URL", "")
        
        if "postgresql" not in db_url:
            logger.error("Invalid database URL format")
            return False
        
        # Password via PGPASSWORD, not argv (see app/db/pg_cli).
        from app.db.pg_cli import libpq_target, scrub
        clean_url, env, password = libpq_target(db_url)
        
        # Run pg_restore
        result = subprocess.run(
            [
                "pg_restore",
                "--clean",  # Drop existing objects before restore
                "--if-exists",  # Don't error if objects don't exist
                # Ownership and grants belong to the server restored onto: a
                # new server's database user is not the one that made the dump.
                "--no-owner",
                "--no-privileges",
                "-d", clean_url,
                dump_path
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=1800  # 30 minute timeout for large databases
        )
        
        # pg_restore exits non-zero for errors it "ignored", and on this stack
        # it always reports a few harmless ones, so the old test ("any error in
        # stderr") called every successful restore a failure. Judge by the
        # errors that remain once the harmless ones are set aside.
        if result.returncode != 0:
            real = restore_errors(scrub(result.stderr, password))
            if real:
                logger.error("pg_restore failed: %s", "; ".join(real[:10]))
                return False
            logger.info("pg_restore finished with only known-harmless messages")
        
        logger.info("Database restored successfully")
        return True
        
    except subprocess.TimeoutExpired:
        logger.error("pg_restore timed out after 30 minutes")
        return False
    except Exception as e:
        logger.error(f"Failed to restore database: {e}")
        return False


async def restore_backup(backup_name: str) -> Dict[str, Any]:
    """
    Restore database from an encrypted backup.
    
    1. Downloads backup from S3
    2. Decrypts with GPG
    3. Restores to database with pg_restore
    4. Cleans up temp files
    
    WARNING: This will overwrite the current database!
    
    Returns dict with status and details.
    """
    config = await get_backup_config()
    if not config:
        return {"status": "error", "message": "Backup not configured"}
    
    # Verify backup exists
    backups = await list_backups()
    if backups["status"] != "success":
        return {"status": "error", "message": "Could not list backups"}
    
    backup_exists = any(b["name"] == backup_name for b in backups.get("backups", []))
    if not backup_exists:
        return {"status": "error", "message": f"Backup not found: {backup_name}"}
    
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            # Step 1: Download from S3
            from app.core.sanitize import sanitize_path_component, sanitize_for_log
            safe_backup_name = sanitize_path_component(backup_name)
            encrypted_path = os.path.join(tmpdir, safe_backup_name)
            decrypted_path = os.path.join(tmpdir, "backup.sql")
            
            logger.info(f"Downloading backup: {sanitize_for_log(safe_backup_name)}...")
            if not await download_backup(safe_backup_name, encrypted_path):
                return {"status": "error", "message": "Failed to download backup from S3"}
            
            encrypted_size = os.path.getsize(encrypted_path)
            
            # Step 2: Decrypt
            logger.info("Decrypting backup...")
            if not decrypt_file(encrypted_path, decrypted_path, config["BACKUP_ENCRYPTION_KEY"]):
                return {"status": "error", "message": "Failed to decrypt backup - check encryption key"}
            
            decrypted_size = os.path.getsize(decrypted_path)

            # Step 3: Snapshot what is about to be overwritten. A restore of the
            # wrong backup, or one that fails half-way, is otherwise final.
            snapshot_dir = os.environ.get("PRE_RESTORE_SNAPSHOT_DIR", "/backups")
            os.makedirs(snapshot_dir, exist_ok=True)
            snapshot_path = os.path.join(
                snapshot_dir, f"pre_restore_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.dump")
            if not create_database_dump(snapshot_path):
                return {"status": "error",
                        "message": "Could not snapshot the current database first, so nothing was restored"}
            logger.info(f"Pre-restore snapshot saved: {snapshot_path}")

            # Step 4: Restore to database
            logger.info("Restoring database...")
            if not restore_database_dump(decrypted_path):
                return {"status": "error", "message": "The database restore failed. The server log has the details."}
            
            logger.info(f"Database restored from backup: {sanitize_for_log(safe_backup_name)}")
            
            return {
                "status": "success",
                "backup_name": backup_name,
                "encrypted_size_bytes": encrypted_size,
                "decrypted_size_bytes": decrypted_size,
                "restored_at": datetime.now(timezone.utc).isoformat(),
                "pre_restore_snapshot": snapshot_path,
                "warning": "Database has been restored. You may need to restart the application."
            }
            
    except Exception as e:
        logger.error(f"Restore failed: {e}")
        # A fixed sentence: the endpoint shows this message to the admin, and
        # exception text can carry a storage endpoint or credential detail.
        return {"status": "error", "message": "The restore stopped unexpectedly; the server log has the details"}



TEST_PREFIX = "pinpoint-connection-test/"


def _test_storage_round_trip(config: Dict[str, str]) -> Dict[str, Any]:
    """Write, read back and delete one small object. Blocking (boto3)."""
    import uuid

    s3 = get_s3_client(config)
    bucket = config["BACKUP_S3_BUCKET"]
    key = f"{TEST_PREFIX}{uuid.uuid4().hex}.txt"
    body = f"Pinpoint 311 backup connection test {datetime.now(timezone.utc).isoformat()}".encode()
    s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="text/plain")
    try:
        got = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    finally:
        s3.delete_object(Bucket=bucket, Key=key)
    if got != body:
        raise ValueError("the object read back did not match what was written")
    return {"bucket": bucket, "endpoint": normalize_endpoint(config.get("BACKUP_S3_ENDPOINT")) or "AWS S3"}


def _test_encryption(passphrase: str) -> None:
    """Encrypt and decrypt a small file with the backup passphrase."""
    with tempfile.TemporaryDirectory() as tmp:
        plain, enc, back = (os.path.join(tmp, n) for n in ("t.txt", "t.gpg", "t.out"))
        with open(plain, "w") as f:
            f.write("pinpoint backup encryption test")
        if not encrypt_file(plain, enc, passphrase):
            raise RuntimeError("encryption failed")
        if not decrypt_file(enc, back, passphrase):
            raise RuntimeError("decryption failed")
        with open(back) as f:
            if f.read() != "pinpoint backup encryption test":
                raise RuntimeError("decrypted content did not match")


async def test_backups() -> Dict[str, Any]:
    """A real check of everything a nightly backup needs, short of running one.

    Returns {ok, detail, steps}. Uses the same settings and client the backup
    job uses, writes one small object under pinpoint-connection-test/ and
    deletes it again. Never raises.
    """
    import asyncio
    from app.services.secret_manager import get_secret

    keys = ["BACKUP_S3_ENDPOINT", "BACKUP_S3_BUCKET", "BACKUP_S3_ACCESS_KEY",
            "BACKUP_S3_SECRET_KEY", "BACKUP_ENCRYPTION_KEY", "BACKUP_S3_REGION"]
    config = {}
    for k in keys:
        v = await get_secret(k)
        if v:
            config[k] = v

    labels = {"BACKUP_S3_BUCKET": "bucket name", "BACKUP_S3_ACCESS_KEY": "access key ID",
              "BACKUP_S3_SECRET_KEY": "secret access key"}
    missing = [labels[k] for k in labels if k not in config]
    if missing:
        return {"ok": False, "detail": "Add the " + ", ".join(missing) + " and save, then test again."}

    steps = []
    try:
        where = await asyncio.to_thread(_test_storage_round_trip, config)
        steps.append(f"Wrote a test file to the {where['bucket']} bucket at {where['endpoint']}, "
                     "read it back, and deleted it.")
    except Exception as exc:
        reason = str(exc)
        try:
            from botocore.exceptions import ClientError
            if isinstance(exc, ClientError):
                err = exc.response.get("Error", {})
                reason = f"{err.get('Code', 'Error')}: {err.get('Message', '')}".strip()
        except Exception:
            pass
        return {"ok": False, "detail": f"The storage service refused the test: {reason[:300]}"}

    if "BACKUP_ENCRYPTION_KEY" not in config:
        return {"ok": False, "detail": "\n".join(steps + [
            "No backup passphrase is set, so backups can't run. Create one below and save it somewhere safe."])}
    try:
        await asyncio.to_thread(_test_encryption, config["BACKUP_ENCRYPTION_KEY"])
        steps.append("Encrypted and decrypted a test file with your backup passphrase.")
    except Exception as exc:
        return {"ok": False, "detail": "\n".join(steps + [f"Encryption check failed: {exc}"])}

    steps.append("Backups are ready. The nightly backup will run on schedule.")
    return {"ok": True, "detail": "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))}


async def test_and_record_backups() -> Dict[str, Any]:
    """test_backups, with the outcome kept for the setup card and health page."""
    result = await test_backups()
    await record_backup_health(bool(result.get("ok")), result.get("detail", ""))
    return result
