from sqlalchemy import BigInteger, Column, Integer, String, DateTime, ForeignKey, JSON, Float, Text, Boolean, Table, UniqueConstraint, CheckConstraint, Index, event, select
from sqlalchemy import false as sa_false
from sqlalchemy.orm import relationship
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.sql import func
from geoalchemy2 import Geometry
from sqlalchemy.dialects.postgresql import JSONB
from datetime import datetime, timezone
from app.db.session import Base
# encryption is imported lazily in hybrid properties to avoid circular imports


# Association table for ServiceDefinition-Department many-to-many
service_departments = Table(
    "service_departments",
    Base.metadata,
    Column("service_id", Integer, ForeignKey("service_definitions.id"), primary_key=True),
    Column("department_id", Integer, ForeignKey("departments.id"), primary_key=True)
)


# Association table for User-Department many-to-many
user_departments = Table(
    "user_departments",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("department_id", Integer, ForeignKey("departments.id"), primary_key=True)
)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, index=True, nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    full_name = Column(String(255))
    hashed_password = Column(String(255), nullable=True)  # Nullable for SSO users
    role = Column(String(20), default="staff")  # admin, staff, researcher
    is_active = Column(Boolean, default=True)
    # Session generation. Every token carries the value it was issued under;
    # bumping it (sign-out, deactivation, role/department change, password
    # reset) ends all of this account's sessions. See app/core/auth.py.
    token_version = Column(Integer, nullable=False, default=0, server_default="0")

    # Auth0 SSO
    auth0_id = Column(String(255), unique=True, index=True)  # Auth0 user ID (sub claim)
    
    notification_preferences = Column(JSON, default={
        "email_new_requests": True,
        "email_status_changes": True,
        "email_comments": True,
        "email_assigned_only": False,
        "sms_new_requests": False,
        "sms_status_changes": False
    })
    phone = Column(String(50))  # Staff phone for SMS alerts
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # When an invite email was last sent to this account (app/tasks/staff_invites.py).
    # Null for accounts never invited, including every account made before invites existed.
    invited_at = Column(DateTime(timezone=True), nullable=True)
    
    # Staff can be assigned to multiple departments
    departments = relationship(
        "Department",
        secondary=user_departments,
        back_populates="staff_members"
    )


class Department(Base):
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, index=True, nullable=False)
    description = Column(Text)
    routing_email = Column(String(255))
    is_active = Column(Boolean, default=True)
    
    # Multi-language support
    translations = Column(JSON, default={})
    # Format: {"en": {"name": "Public Works", "description": "..."}, "es": {...}}
    
    services = relationship(
        "ServiceDefinition",
        secondary=service_departments,
        back_populates="departments"
    )
    
    staff_members = relationship(
        "User",
        secondary=user_departments,
        back_populates="departments"
    )


class ServiceDefinition(Base):
    __tablename__ = "service_definitions"
    __table_args__ = (
        CheckConstraint(
            "location_mode IN ('required', 'optional', 'hidden')",
            name="ck_service_definitions_location_mode",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    service_code = Column(String(50), unique=True, index=True, nullable=False)
    service_name = Column(String(100), nullable=False)
    description = Column(Text)
    icon = Column(String(50), default="AlertCircle")  # Lucide icon name
    is_active = Column(Boolean, default=True)
    display_order = Column(Integer, default=0)  # Controls display ordering (lower = first)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Routing configuration
    # Optional service-level agreement: target hours from submission to closure.
    # NULL = no SLA set for this category (the feature is entirely opt-in).
    sla_hours = Column(Integer, nullable=True)

    routing_mode = Column(String(50), default="township")  # township, third_party, road_based
    routing_config = Column(JSON, default={})

    # Whether residents are asked where: "required", "optional" or "hidden"
    # (no map; a location sent anyway is dropped). A column rather than a key in
    # routing_config because the admin editor rebuilds routing_config wholesale
    # on every save and would silently drop a key it does not know about.
    # Rules live in services/location_policy.py.
    location_mode = Column(String(16), nullable=False, default="optional", server_default="optional")

    # Every report in this category is kept off the public map and list,
    # including ones already filed. Evaluated at query time (see
    # services/public_visibility.py), so turning it off brings them all back.
    # Hides nothing from staff and deletes, redacts or re-encrypts nothing.
    hidden_from_public = Column(Boolean, nullable=False, default=False, server_default='false')
    # For third_party: { "url": "...", "message": "..." }
    # For road_based: { 
    #   "default": "township|third_party", 
    #   "township_roads": ["Main St", ...],
    #   "county_roads": ["County Rd 1", ...],
    #   "third_party_url": "...", 
    #   "third_party_message": "..." 
    # }
    
    # Multi-language support
    translations = Column(JSON, default={})
    # Format: {
    #   "en": {"service_name": "Pothole Repair", "description": "Report road damage"},
    #   "es": {"service_name": "Reparación de Baches", "description": "Reportar daños"},
    #   ...
    # }
    
    assigned_department_id = Column(Integer, ForeignKey("departments.id"))
    assigned_department = relationship("Department", foreign_keys=[assigned_department_id])
    
    departments = relationship(
        "Department",
        secondary=service_departments,
        back_populates="services"
    )


class PiiIndexKey(Base):
    """The key behind ServiceRequest.resident_*_index, wrapped by the PII
    envelope (and so by the town's KMS when one is configured). One row."""
    __tablename__ = "pii_index_keys"

    id = Column(Integer, primary_key=True)
    wrapped_key = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ServiceRequest(Base):
    __tablename__ = "service_requests"

    id = Column(Integer, primary_key=True, index=True)
    service_request_id = Column(String(50), unique=True, index=True, nullable=False)
    
    # Service info
    service_code = Column(String(50), index=True, nullable=False)
    service_name = Column(String(100), nullable=False)
    description = Column(Text, nullable=False)
    
    # Status
    status = Column(String(20), default="open", index=True)  # open, in_progress, closed
    priority = Column(Integer, default=5)  # 1-10
    
    # Location
    address = Column(String(500))
    lat = Column(Float)
    long = Column(Float)
    location = Column(Geometry("POINT", srid=4326))
    
    # Reporter info (PII - encrypted with Google KMS or Fernet fallback)
    # These columns store encrypted values - use hybrid properties for access
    # Text, not String(n). The width has now been wrong twice, and for the same
    # reason both times: a ciphertext's length is set by whichever key service
    # wrapped it, and that is a per-town choice this file cannot see.
    #
    #   200  the original. Google KMS produces ~225 characters -- prefix,
    #        wrapped data key, nonce, ciphertext -- so every phone write failed
    #        with StringDataRightTruncation the moment a cloud key service was
    #        configured, and the nightly re-wrap could never finish.
    #   500  chosen against that ~225. Azure Key Vault wraps the data key with
    #        the vault's RSA key: 684 bytes, ~912 characters base64. So the day
    #        a town's Key Vault permissions were finally right, every resident
    #        submission began failing -- and the failure surfaced as an opaque
    #        "Request failed" on the report form.
    #
    # There is no number here that is safe against the next provider, so there
    # is no number. Truncating ciphertext is never recoverable, and Postgres
    # stores text and varchar identically.
    _first_name_encrypted = Column("first_name", Text)  # Encrypted storage
    _last_name_encrypted = Column("last_name", Text)   # Encrypted storage
    _email_encrypted = Column("email", Text, nullable=False)  # Encrypted storage
    _phone_encrypted = Column("phone", Text)  # Encrypted storage

    # Keyed fingerprints of the normalised email and full name, for the opt-in
    # "Resident history" lookup. Never the value itself; see core/resident_index.
    # Kept in step by the setters below, so a retention scrub (which rewrites
    # the fields to sentinels) clears them too.
    resident_email_index = Column(String(64), index=True)
    resident_phone_index = Column(String(64), index=True)
    resident_name_index = Column(String(64), index=True)
    # NULL until resident_index.maintain() has fingerprinted (or confirmed)
    # the row under the current resident_index.VERSION.
    pii_index_version = Column(Integer)

    # Both setters below run on the request path, so they never load the key
    # or touch the database: they fingerprint only with a key already in
    # memory while the module is on (resident_index.ready_key). Either way the
    # row is marked unconfirmed (pii_index_version NULL), and
    # resident_index.maintain() -- in a thread, every few minutes -- fills or
    # confirms it. That also makes a half-finished pair (name set, email not)
    # impossible to leave behind as "done".
    def _reindex_email(self, plaintext):
        from app.core import resident_index
        key = resident_index.ready_key()
        self.resident_email_index = resident_index.email_index(plaintext, key=key) if key else None
        self.pii_index_version = None

    def _reindex_phone(self, plaintext):
        from app.core import resident_index
        key = resident_index.ready_key()
        self.resident_phone_index = resident_index.phone_index(plaintext, key=key) if key else None
        self.pii_index_version = None

    def _reindex_name(self, **changed):
        from app.core import resident_index
        pending = self.__dict__.setdefault("_pii_plain_names", {})
        pending.update(changed)
        key = resident_index.ready_key()
        if key:
            first = pending["first"] if "first" in pending else self.first_name
            last = pending["last"] if "last" in pending else self.last_name
            self.resident_name_index = resident_index.name_index(first, last, key=key)
        else:
            self.resident_name_index = None
        self.pii_index_version = None

    @hybrid_property
    def first_name(self):
        """Decrypt first name when accessing."""
        if self._first_name_encrypted:
            try:
                from app.core.encryption import decrypt_pii
                return decrypt_pii(self._first_name_encrypted)
            except Exception:
                return None  # never expose raw ciphertext
        return None
    
    @first_name.setter
    def first_name(self, value):
        """Encrypt first name when setting. Never stores plaintext PII."""
        if value:
            from app.core.encryption import encrypt_pii
            self._first_name_encrypted = encrypt_pii(value)
        else:
            self._first_name_encrypted = None
        self._reindex_name(first=value)
    
    @hybrid_property
    def last_name(self):
        """Decrypt last name when accessing."""
        if self._last_name_encrypted:
            try:
                from app.core.encryption import decrypt_pii
                return decrypt_pii(self._last_name_encrypted)
            except Exception:
                return None  # never expose raw ciphertext
        return None
    
    @last_name.setter
    def last_name(self, value):
        """Encrypt last name when setting. Never stores plaintext PII."""
        if value:
            from app.core.encryption import encrypt_pii
            self._last_name_encrypted = encrypt_pii(value)
        else:
            self._last_name_encrypted = None
        self._reindex_name(last=value)
    
    @hybrid_property
    def email(self):
        """Decrypt email when accessing."""
        if self._email_encrypted:
            try:
                from app.core.encryption import decrypt_pii
                return decrypt_pii(self._email_encrypted)
            except Exception:
                return ""  # never expose raw ciphertext
        return ""
    
    @email.setter
    def email(self, value):
        """Encrypt email when setting. Never stores plaintext PII."""
        if value:
            from app.core.encryption import encrypt_pii
            self._email_encrypted = encrypt_pii(value)
        else:
            self._email_encrypted = ""
        self._reindex_email(value)
    
    @hybrid_property
    def phone(self):
        """Decrypt phone when accessing."""
        if self._phone_encrypted:
            try:
                from app.core.encryption import decrypt_pii
                return decrypt_pii(self._phone_encrypted)
            except Exception:
                return None  # never expose raw ciphertext
        return None
    
    @phone.setter
    def phone(self, value):
        """Encrypt phone when setting. Never stores plaintext PII."""
        if value:
            from app.core.encryption import encrypt_pii
            self._phone_encrypted = encrypt_pii(value)
        else:
            self._phone_encrypted = None
        self._reindex_phone(value or None)
    
    # Resident's preferred language (captured from UI at submission)
    preferred_language = Column(String(10), default="en")  # ISO 639-1 code (en, es, hi, etc.)
    # The resident asked not to be contacted about this report (a clerk unticks
    # "Send the caller a confirmation" at intake). Every resident notification
    # -- confirmation and later status updates, staff- or vendor-made --
    # honors it.
    contact_opt_out = Column(Boolean, nullable=False, default=False, server_default='false')
    
    # Metadata
    source = Column(String(50), default="resident_portal")  # resident_portal, phone, walk_in, email, other
    media_urls = Column(JSON, default=[])  # Array of up to 3 photo URLs/base64

    # Photos the redactor could not clear, parked out of sight of every public
    # surface: [{"media": <data URI>, "reason": "provider-error"|...}].
    #
    # Deliberately a separate column rather than a flag alongside media_urls.
    # Every public path in the system -- the Open311 API, the map, the research
    # export, a public-records response -- reads media_urls, and each of them is
    # a place to forget a filter. A photo that is not in that column cannot be
    # published by forgetting anything.
    #
    # Reached when the detector times out or errors: we do not know whether
    # there is a face in the photo, so it is neither published nor thrown away.
    # Staff look at it and release it into media_urls if it is fine. The report
    # itself goes through either way -- a moderation outage must not cost a
    # resident their pothole report.
    media_pending_review = Column(JSON, default=[])

    @property
    def photos_pending_review(self) -> int:
        """How many held photos this report is carrying, as a plain number.

        The held photos themselves are unredacted and stay on the staff-only
        detail schema. The *count* is not sensitive and is the only thing the
        surfaces that need to act on it require: a staff queue needs to know
        which reports to open, and a resident needs to know their photo is
        waiting rather than lost. Both used to have no way to ask, so a held
        photo sat on a report nobody opened until the retention job removed it.
        """
        return len(self.media_pending_review or [])

    # Public-feed visibility, chosen by the resident at submission.
    #   True  (default) - appears in the public feed/map and public list APIs
    #   False ("unlisted") - excluded from every public listing, but still fully
    #          viewable by anyone holding the direct tracking link, and always
    #          visible to town staff. Never means "hidden from staff".
    is_public = Column(Boolean, default=True, server_default='true', nullable=False, index=True)

    # Staff's decision to take this report off the public tracker and map, so a
    # town's public listing does not become a decade of closed potholes.
    #   False (default) - listed, subject to is_public and the town's policy
    #   True  - excluded from public listings. Still reachable by its tracking
    #           link, still fully visible to staff, still in research exports.
    #
    # Deliberately NOT `is_public`. That column records what the RESIDENT asked
    # for, and staff overwriting it would both lose the resident's answer and
    # make "unarchive" republish a report somebody had asked to keep unlisted.
    # Two decisions, two columns, and the public listing requires both.
    public_archived = Column(Boolean, default=False, server_default='false', nullable=False, index=True)

    # AI Analysis
    ai_analysis = Column(JSON)

    # Content moderation. Set by the moderation wordlist / cloud classifier when
    # mild profanity turns up in the report OR in any public comment on it, and
    # it means "a human should look at this". Anyone can cause it: the public
    # comment endpoint is unauthenticated by design.
    flagged = Column(Boolean, default=False, server_default='false', nullable=False)
    flag_reason = Column(String(255))

    # Legal hold: this record is exempt from the retention schedule until an
    # administrator lifts it. Admin-only, and its own column ON PURPOSE.
    #
    # It used to BE `flagged`. Retention skipped flagged rows forever and
    # reported them to the admin as "under legal hold", while
    # `add_public_comment` -- unauthenticated, by design -- set the same column
    # on any moderation hit. So a stranger typing mild profanity into a public
    # comment on somebody else's report permanently exempted that reporter's
    # name, email, phone and address from the town's own retention policy, and
    # the admin's legal-hold list filled up with reports nobody had placed a
    # hold on. Two meanings, two columns; only the admin path writes this one.
    legal_hold = Column(Boolean, default=False, server_default='false', nullable=False, index=True)
    
    # Timestamps
    requested_datetime = Column(DateTime(timezone=True), server_default=func.now())
    updated_datetime = Column(DateTime(timezone=True), onupdate=func.now())
    closed_datetime = Column(DateTime(timezone=True))
    
    # Staff notes
    staff_notes = Column(Text)
    assigned_department_id = Column(Integer, ForeignKey("departments.id"))
    assigned_department = relationship("Department", foreign_keys=[assigned_department_id])
    assigned_to = Column(String(100))
    
    # Matched asset from map layers (detected on submit)
    matched_asset = Column(JSON)  # { layer_name, asset_id, asset_type, properties, distance_meters }

    # Which polygon features of the town's context layers (tax parcels, zones,
    # districts) this report fell inside, captured at intake:
    #   [{layer_id, layer_name, feature_id, feature_key, label, properties}]
    # `properties` is the layer's staff allowlist ONLY, snapshotted then -- the
    # GIS history. Re-uploading a layer does not rewrite what the parcel record
    # said when the report came in. Staff-only: never on a public schema.
    # JSONB on Postgres so "reports in this parcel" is an indexed containment
    # query. See app/services/gis_layers.py.
    gis_context = Column(JSON().with_variant(JSONB(), "postgresql"), nullable=True)
    
    # Custom question responses from resident portal
    custom_fields = Column(JSON)  # { question_id: answer }
    
    # Closed sub-status (when status = 'closed')
    closed_substatus = Column(String(30))  # no_action, resolved, third_party
    completion_message = Column(Text)  # Staff message when closing
    completion_photo_url = Column(String(500))  # Photo proof of resolution
    
    # Soft delete support
    deleted_at = Column(DateTime(timezone=True), index=True)
    deleted_by = Column(String(100))  # Username who deleted
    delete_justification = Column(Text)
    
    # Vertex AI Analysis
    ai_summary = Column(Text)  # AI-generated summary
    ai_classification = Column(String(100))  # AI category classification
    # NOTE: AI priority score is stored ONLY in ai_analysis JSON, not as a separate column
    # This ensures staff must explicitly accept AI suggestions before they take effect
    manual_priority_score = Column(Float)  # Human-approved priority (1-10), required for prioritization
    ai_analyzed_at = Column(DateTime(timezone=True))
    
    # Document retention / archival
    archived_at = Column(DateTime(timezone=True), index=True)  # When record was archived


class RequestComment(Base):
    """Two-way comments on service requests with visibility control"""
    __tablename__ = "request_comments"

    id = Column(Integer, primary_key=True, index=True)
    service_request_id = Column(Integer, ForeignKey("service_requests.id"), nullable=False, index=True)
    
    # Author info
    user_id = Column(Integer, ForeignKey("users.id"))
    username = Column(String(100), nullable=False)
    
    # Comment content
    content = Column(Text, nullable=False)
    
    # Visibility: internal (staff only) or external (visible to resident)
    visibility = Column(String(20), default="internal")  # internal, external

    # Set when the comment was imported from an external platform:
    # "<integration_id>:<external_comment_id>". Prevents re-import and echo-back.
    external_ref = Column(String(200), index=True)

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    
    # Relationships
    service_request = relationship("ServiceRequest", backref="comments")


class RequestAccessGrant(Base):
    """A person or department tagged on a request, and so able to open it.

    Department scoping (api/scoping.py) keeps a request to its own department.
    Tagging someone from another department in an internal note asks them to
    look, so it lets them: the author is told so before the note is sent. One
    of user_id / department_id is set.
    """
    __tablename__ = "request_access_grants"
    __table_args__ = (
        CheckConstraint("(user_id IS NULL) <> (department_id IS NULL)",
                        name="ck_request_access_grants_one_target"),
    )

    id = Column(Integer, primary_key=True)
    service_request_id = Column(Integer, ForeignKey("service_requests.id", ondelete="CASCADE"),
                                nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="CASCADE"), index=True)
    comment_id = Column(Integer, ForeignKey("request_comments.id", ondelete="SET NULL"))
    granted_by = Column(String(100), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class RequestAuditLog(Base):
    """Audit trail for all changes to service requests"""
    __tablename__ = "request_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    service_request_id = Column(Integer, ForeignKey("service_requests.id"), nullable=False, index=True)
    
    # Action type: submitted, status_change, department_assigned, staff_assigned,
    # comment_added, legal_hold, public_archive
    action = Column(String(50), nullable=False)
    
    # What changed
    old_value = Column(String(255))  # Previous value (e.g., "open", department name)
    new_value = Column(String(255))  # New value (e.g., "in_progress", department name)
    
    # Who made the change
    actor_type = Column(String(20), nullable=False)  # "resident" or "staff"
    actor_name = Column(String(100))  # Username or "Resident"
    
    # When (Python-side default so the value is present at insert time for hashing)
    # `lambda` rather than `datetime.utcnow`, which is a *reference* and so
    # survived the sweep that fixed the calls. SQLAlchemy invokes it at insert
    # and gets a naive value for a timestamptz column -- and this one is hashed
    # into the audit chain, so the offset would be baked into the entry.
    created_at = Column(DateTime(timezone=True), server_default=func.now(),
                        default=lambda: datetime.now(timezone.utc))

    # Additional context (JSON for flexibility)
    extra_data = Column(JSON)  # { substatus, completion_message, etc. }

    # Tamper-evidence: SHA-256 hash chain (immutable public-records audit trail).
    # entry_hash = SHA256(previous_hash + canonical(this row)); computed
    # automatically on insert (see the before_insert listener below). Any
    # alteration or deletion of a row breaks the chain and is detectable via
    # the audit-log verify endpoint.
    previous_hash = Column(String(64))
    entry_hash = Column(String(64))

    # Relationship
    service_request = relationship("ServiceRequest", backref="audit_logs")


class AuditAnchor(Base):
    """Append-only anchor of the request-audit hash-chain head.

    The HMAC chain detects tampering *within* the DB, but an attacker with full
    DB write access could rewrite the chain and re-anchor it. Periodically
    recording the chain head here AND emitting it to the application log (which
    ships to external aggregation in hosted mode) means the head at each point
    in time also lives outside this table — so a silent full-history rewrite
    would have to defeat the external log too. Never updated or deleted."""
    __tablename__ = "audit_anchors"

    id = Column(Integer, primary_key=True, index=True)
    # `lambda` rather than `datetime.utcnow`, which is a *reference* and so
    # survived the sweep that fixed the calls. SQLAlchemy invokes it at insert
    # and gets a naive value for a timestamptz column -- and this one is hashed
    # into the audit chain, so the offset would be baked into the entry.
    created_at = Column(DateTime(timezone=True), server_default=func.now(),
                        default=lambda: datetime.now(timezone.utc))
    head_hash = Column(String(64))   # latest RequestAuditLog.entry_hash at anchor time
    entry_count = Column(Integer)    # number of hashed entries at anchor time
    # The auth/admin audit chain (audit_logs) at the same moment. Verification
    # checks each of these is still in the chain at the same position with
    # the same count before it, so deleting the tail is detectable. Null on
    # anchors written before the chain was anchored.
    auth_head_id = Column(Integer)          # audit_logs.id of the head
    auth_head_hash = Column(String(64))     # its entry_hash
    auth_entry_count = Column(Integer)      # rows with id <= auth_head_id
    auth_legacy_count = Column(Integer)     # of those, chain_version 1 rows


def _canonical_request_audit(action, old_value, new_value, actor_type,
                             actor_name, created_at, extra_data, previous_hash) -> str:
    """Deterministic serialization of a request-audit row for hashing."""
    import json as _json
    return _json.dumps({
        "action": action,
        "old_value": old_value,
        "new_value": new_value,
        "actor_type": actor_type,
        "actor_name": actor_name,
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at),
        "extra_data": extra_data,
        "previous_hash": previous_hash,
    }, sort_keys=True, separators=(",", ":"), default=str)


def _audit_chain_key() -> bytes:
    """Server-held HMAC key for the audit chain, derived from SECRET_KEY.

    An unkeyed hash chain only detects *accidental* edits: anyone who can
    write to the DB can rewrite a row and recompute every hash after it with
    the public algorithm. Keying the chain with a secret the DB does not hold
    means a database-only attacker cannot forge a chain that verifies.
    """
    import hashlib as _hashlib
    from app.core.config import get_settings
    return _hashlib.sha256(b"pinpoint311-audit-chain:" + get_settings().secret_key.encode("utf-8")).digest()


def compute_request_audit_hash(row: "RequestAuditLog", previous_hash) -> str:
    """HMAC-SHA256 over the canonical row + previous hash (current scheme)."""
    import hmac as _hmac
    import hashlib as _hashlib
    canonical = _canonical_request_audit(
        row.action, row.old_value, row.new_value, row.actor_type,
        row.actor_name, row.created_at, row.extra_data, previous_hash,
    )
    return _hmac.new(_audit_chain_key(), canonical.encode("utf-8"), _hashlib.sha256).hexdigest()


def compute_request_audit_hash_legacy(row: "RequestAuditLog", previous_hash) -> str:
    """Unkeyed SHA-256 (pre-HMAC scheme) — verification accepts it for rows
    written before the upgrade so historical chains still validate."""
    import hashlib as _hashlib
    canonical = _canonical_request_audit(
        row.action, row.old_value, row.new_value, row.actor_type,
        row.actor_name, row.created_at, row.extra_data, previous_hash,
    )
    return _hashlib.sha256(canonical.encode("utf-8")).hexdigest()


import itertools as _itertools
from sqlalchemy.orm import Session as _Session

# Monotonic creation counter → deterministic chain order even when several
# audit rows are created in the same commit (e.g. a status change that also
# reassigns a department in one transaction).
_audit_seq = _itertools.count()


@event.listens_for(RequestAuditLog, "init")
def _stamp_audit_seq(target, args, kwargs):
    target._seq = next(_audit_seq)


@event.listens_for(_Session, "before_flush")
def _request_audit_hash_chain(session, flush_context, instances):
    """Chain new request-audit rows into a SHA-256 hash chain at flush time.

    Runs once per flush over all pending RequestAuditLog inserts (in creation
    order), seeding from the last persisted entry_hash. Works under the async
    engine and needs no changes at the ~15 call sites that create audit rows.
    """
    pending = [o for o in session.new if isinstance(o, RequestAuditLog)]
    if not pending:
        return
    pending.sort(key=lambda o: getattr(o, "_seq", 0))
    # Serialise writers, as _auth_audit_hash_chain does: without the lock two
    # transactions read the same last hash and both link to it, forking the
    # chain so verification reports tampering that never happened.
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text as _text
        from app.core import audit_chain as _chain
        session.execute(_text("SELECT pg_advisory_xact_lock(:k)"), {"k": _chain.REQUEST_CHAIN_LOCK_KEY})
    tbl = RequestAuditLog.__table__
    running = session.execute(
        select(tbl.c.entry_hash).order_by(tbl.c.id.desc()).limit(1)
    ).scalar()
    for row in pending:
        if row.created_at is None:
            row.created_at = datetime.now(timezone.utc)
        row.previous_hash = running
        row.entry_hash = compute_request_audit_hash(row, running)
        running = row.entry_hash



@event.listens_for(_Session, "before_flush")
def _auth_audit_hash_chain(session, flush_context, instances):
    """Chain new audit_logs rows (chain version 2, see app/core/audit_chain).

    Every ORM insert goes through here, including the few call sites that
    build AuditLog directly instead of using AuditService. On Postgres a
    transaction-scoped advisory lock is held from reading the previous hash
    until commit, so two writers cannot both link to the same predecessor and
    fork the chain; ids are drawn under the lock, so id order is chain order.
    """
    pending = [o for o in session.new if isinstance(o, AuditLog)]
    if not pending:
        return
    from sqlalchemy import inspect as _inspect, text as _text
    from app.core import audit_chain as _chain
    # Insert order is the order the unit of work assigns ids in.
    pending.sort(key=lambda o: _inspect(o).insert_order)
    if session.get_bind().dialect.name == "postgresql":
        session.execute(_text("SELECT pg_advisory_xact_lock(:k)"), {"k": _chain.CHAIN_LOCK_KEY})
    tbl = AuditLog.__table__
    running = session.execute(
        select(tbl.c.entry_hash).order_by(tbl.c.id.desc()).limit(1)
    ).scalar()
    for row in pending:
        _chain.seal(row, running)
        running = row.entry_hash



class SystemSettings(Base):
    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True, index=True)
    township_name = Column(String(200), default="Your Township")
    logo_url = Column(String(500))
    favicon_url = Column(String(500))
    hero_text = Column(String(500), default="How can we help?")
    primary_color = Column(String(7), default="#6366f1")
    custom_domain = Column(String(255))  # For custom domain configuration
    # Product features with nothing to configure: no provider, no credentials,
    # no card on the setup page. Anything that *does* have a provider behind it
    # lives in `capability_switches` below -- see capability_switches.py for why
    # the two are separate and which belongs where.
    #
    # `ai_analysis`, `sms_alerts` and `email_notifications` used to be here as
    # well, duplicating a decision the setup page also owned.
    modules = Column(JSON, default={
        "unlisted_reports": False,
        "research_portal": False,
        "platform_feedback": False,
        # Staff see a resident's other reports and can search by resident
        # email or full name. Off by default; see api/resident_history.py.
        "resident_history": False,
    })
    # Where a resident is sent if they want to say more than the one-tap
    # platform-feedback question allows: a plain `mailto:` target, rendered as a
    # link and nothing else. See PlatformFeedback below for why longer feedback
    # deliberately never reaches this database.
    #
    # NULL or blank means the offer is not rendered at all. A dead or wrong
    # address is worse than no offer, so there is no default baked in here or
    # anywhere else in the code -- every deployment types its own.
    platform_feedback_email = Column(String(255))
    # Which integrations the town wants, independent of whether they are set up.
    #
    # The third fact about a capability, and the one that had nowhere to live:
    # credentials being stored and the town intending to use them are different
    # claims, and without this an admin could only stop a configured integration
    # by deleting the credential. {} means "never answered", which reads as the
    # behaviour that shipped before the switch existed rather than as "off".
    capability_switches = Column(JSON, default=dict)
    # Which research field packs this town releases: {pack_id: bool}. An absent
    # key means the pack's own default (see research.RESEARCH_PACKS_DEF) — ON
    # for the analytical packs so an upgrade changes nothing, OFF for the two
    # packs whose fields characterize a resident's own message. Enforced
    # server-side at row build (allowed_research_columns), never in a UI.
    research_packs = Column(JSON, default=dict)
    # When somebody said they were finished setting this town up. NULL means
    # nobody has, which is what opens the setup guide on sign-in.
    #
    # A marker rather than a derived answer. "Is everything configured" is the
    # obvious proxy and it is wrong in the direction that matters: a town that
    # deliberately switches most things off never satisfies it, so the guide
    # would greet it on every login forever -- and a banner that never goes away
    # is one people stop reading. Being finished is a thing a person says.
    setup_completed_at = Column(DateTime(timezone=True))
    township_boundary = Column(JSON)  # GeoJSON boundary from OpenStreetMap
    
    # Multi-language support
    translations = Column(JSON, default={})
    # Format: {"en": {"township_name": "...", "hero_text": "..."}, "es": {...}}
    
    # Social media links for resident portal footer
    social_links = Column(JSON, default=[])
    # Format: [{"platform": "facebook", "url": "https://...", "icon": "Facebook"}, ...]
    
    # Customizable legal documents (Markdown, null = use default)
    privacy_policy = Column(Text)  # Custom privacy policy content
    terms_of_service = Column(Text)  # Custom terms of service content
    accessibility_statement = Column(Text)  # Custom accessibility statement
    
    # Document retention configuration
    #
    # No defaults, deliberately, on either of the two columns that decide what
    # gets destroyed. The product used to supply both — a per-state period from
    # a table of 51 unverified entries, and a fixed list of seven fields — so
    # every town ran a destruction schedule it had never chosen. NULL on either
    # is read as "not configured", and an unconfigured town archives nothing at
    # all; see app/services/retention_config.py.
    #
    # How long a closed request is kept, in days. One period for every record,
    # not a schedule broken down by record class — the UI says so, because a
    # real retention schedule distinguishes a routine pothole report from one
    # attached to a claim and this does not.
    retention_days = Column(Integer)
    retention_mode = Column(String(20), default="redact")  # "redact" or "purge"

    # How many days a CLOSED report stays on the public tracker and map. This is
    # decluttering, not retention and not privacy: nothing is deleted, redacted
    # or hidden from staff, the tracking link keeps working, and research
    # exports still include the report. NULL or 0 means everything stays listed.
    #
    # Applied at query time (app/services/public_visibility.py), never stamped
    # onto rows, so changing the number is instantly retroactive in both
    # directions and clearing it puts the whole history back.
    public_archive_days = Column(Integer)
    # Which fields a retention run clears. NULL means never configured, and
    # that is all it means: there is no list we can supply on a town's behalf,
    # because the list is what is permanently destroyed.
    retention_scrub_fields = Column(JSON)

    # The town's own clock, for display only. Everything is stored in UTC and
    # stays that way; this is what a clerk's screen converts into.
    timezone = Column(String(64))

    # Instance-wide legal / litigation hold. When true, ALL retention purging is
    # suspended (nothing is deleted or anonymized) until it is lifted. Either the
    # town or the state can place it; the state sets it via the provisioning API.
    legal_hold = Column(Boolean, default=False, server_default='false', nullable=False)
    # State-pushed managed policy (retention, legal hold, PII mode, …). When a key
    # is present here it is state-controlled and the town cannot override it.
    managed_policy = Column(JSON, default={})
    # Live AI model discovery cache: {provider: {models, source, fetched_at}}.
    # Refreshed on demand (admin "Refresh models") and by a daily Celery task.
    ai_models_cache = Column(JSON, default={})

    # Credential keys this instance's host supplied rather than the town, as a
    # list of key names (never values). It is a record of ownership, and every
    # rule about host-provided credentials reads it: the host may replace or
    # withdraw what is on this list and nothing else, and a town admin typing
    # their own value into the same box takes the key off it -- after which the
    # host can no longer touch it. See app/services/host_secrets.py.
    host_provided_keys = Column(JSON, default=[])

    # The operator answering the "Register your deployment" prompt once, for the
    # whole deployment. This is a different act from the per-browser dismissal
    # in components/StayInformed.tsx: that is one person putting a nudge aside
    # for themselves, which is why it lives in their localStorage. This says the
    # question has been settled for the instance -- typically because it is a
    # demo or a fleet member that registered elsewhere -- so the prompt stops
    # appearing for everybody, in every browser.
    #
    # False on every existing install and on every new one: an operator has to
    # say so, and until they do nothing changes.
    registration_prompt_dismissed = Column(
        Boolean, default=False, server_default='false', nullable=False
    )

    # Last-seen status per proactive health check ({check_key: status}), so the
    # alerting task only emails admins when a check crosses into a worse state.
    health_alert_state = Column(JSON, default={})

    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


#: The one question the platform-feedback module asks, and its only permitted
#: answers, ordered best-to-worst. Ordinal, not numeric: "somewhat easier" is
#: better than "no difference", but the gap between them is not a unit and
#: nothing in this codebase averages them into one.
#:
#: Wording lives in the frontend (components/PlatformFeedback.tsx); these are
#: the stored tokens, and they are stable identifiers -- rewording the question
#: must not orphan the answers already collected.
PLATFORM_FEEDBACK_ANSWERS = (
    "much_easier",
    "somewhat_easier",
    "no_difference",
    "somewhat_harder",
    "much_harder",
)


class PlatformFeedback(Base):
    """One anonymous answer to one multiple-choice question about Pinpoint.

    WHAT IS STORED, AND WHY IT IS ONLY THIS
    ---------------------------------------
    Two columns: which of five ordered options was tapped, and when. That is
    the whole record. There is deliberately no user id, no session id, no
    cookie, no IP address (not even a hashed one), no user agent, no report id
    and no free text -- so a row cannot be attributed to a person by anyone
    holding the database, and the module needs no retention rule of its own
    because there is nothing in it to retain.

    NO FREE TEXT, ON PURPOSE
    ------------------------
    This is a municipal system. Anything a resident types is stored in the
    town's own database and is therefore potentially responsive to a
    public-records request, and it can contain the resident's own name, address
    or phone number without anybody intending it to. That creates a scrubbing
    obligation, a moderation obligation and a disclosure risk out of all
    proportion to the value of the sentence.

    So the resident who wants to say more is offered a `mailto:` link to the
    address in `SystemSettings.platform_feedback_email` instead. The mail goes
    to a mailbox, not to this table: there is nothing resident-typed to appear
    in a records request, nothing to exclude from an export, and nothing to
    moderate. This follows the precedent set by RESEARCH_PACKS_DEF in
    api/research.py, where a deselected pack must never *generate* the data at
    all, precisely so it cannot be asked for later.

    WHERE THIS MAY NOT GO
    ---------------------
    Feedback about the platform is not part of a service request, so it is
    structurally absent from the research export, the Open311 API, the
    work-order/govtech payloads and every public map or tracker surface -- none
    of which read this table. That absence is pinned by tests rather than left
    to luck: see tests/test_platform_feedback.py and the NEVER set in
    tests/test_work_order_payload.py. Aggregate sentiment about a vendor is not
    something to ship to a vendor, and it is not research data a town agreed to
    release.

    Staff see aggregates. There are no individual records to show them.
    """

    __tablename__ = "platform_feedback"
    __table_args__ = (
        # The constraint, not just the enum in Python. A bad value has to be
        # impossible in the column, or "constrained categorical" is a claim
        # about the API layer rather than about the data.
        CheckConstraint(
            "platform_experience IN ('" + "', '".join(PLATFORM_FEEDBACK_ANSWERS) + "')",
            name="ck_platform_feedback_answer",
        ),
        Index("ix_platform_feedback_submitted_at", "submitted_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    # Which of PLATFORM_FEEDBACK_ANSWERS was chosen.
    platform_experience = Column(String(20), nullable=False)
    # When. Nothing finer-grained is ever shown: staff see counts by month, so
    # a timestamp cannot be used to line a row up against a report filed in the
    # same second.
    submitted_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DisclaimerAcknowledgment(Base):
    """Log of user acknowledgments that 311 is for non-emergency use only.
    Stored for legal protection and audit purposes."""
    __tablename__ = "disclaimer_acknowledgments"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(64), index=True, nullable=False)  # Browser session/fingerprint
    ip_address = Column(String(45))  # IPv4 or IPv6
    user_agent = Column(String(500))
    acknowledged_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    disclaimer_version = Column(String(10), default="1.0")  # Track disclaimer version for updates


class SystemSecret(Base):
    __tablename__ = "system_secrets"

    id = Column(Integer, primary_key=True, index=True)
    key_name = Column(String(100), unique=True, index=True, nullable=False)
    key_value = Column(Text)  # Should be encrypted in production
    description = Column(String(255))
    is_configured = Column(Boolean, default=False)


class MapLayer(Base):
    """Custom GeoJSON layers for township assets (parks, storm drains, utilities, etc.)"""
    __tablename__ = "map_layers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)  # "Parks", "Storm Drains", etc.
    description = Column(String(500))
    layer_type = Column(String(50))  # polygon, line, point, or auto-detected
    
    # Styling
    fill_color = Column(String(20), default="#3b82f6")
    stroke_color = Column(String(20), default="#1d4ed8")
    fill_opacity = Column(Float, default=0.3)
    stroke_width = Column(Integer, default=2)
    
    # GeoJSON data
    geojson = Column(JSON, nullable=False)
    
    # Visibility
    is_active = Column(Boolean, default=True)
    show_on_resident_portal = Column(Boolean, default=True)
    
    # Category association - which service categories this layer applies to
    service_codes = Column(JSON, default=list)  # ["streetlight", "pothole", etc.] - empty = all categories
    # Polygon context layers only: the categories whose residents see the
    # outlines (report form map, Community Requests map). Separate from
    # service_codes, which decides the reports staff get the context on.
    # Empty or NULL = all categories.
    resident_service_codes = Column(JSON, nullable=True)
    
    # Polygon routing behavior
    routing_mode = Column(String(20), default="none")  # none, log, block
    visible_on_map = Column(Boolean, default=True)  # Whether to render the layer visually
    
    # Routing for polygons (redirect requests within polygon to third-party)
    routing_config = Column(JSON)  # { "message": "...", "contacts": [{ "name": "...", "phone": "...", "url": "..." }] }

    # Where the features live. "inline": in `geojson` above (point layers and
    # the small hand-drawn routing polygons this table started with). "table":
    # one row per feature in map_layer_features, with `geojson` left as an
    # empty FeatureCollection -- tax parcels are tens of thousands of polygons,
    # far too many to ship in one JSON column to every browser.
    feature_storage = Column(String(10), nullable=False, default="inline", server_default="inline")
    # Context layers (routing_mode == "context"). Which property identifies a
    # feature (PARCEL_ID, PIN...), which one labels it, and which ones staff
    # may see -- an allowlist chosen from `available_properties`, empty by
    # default. Nothing outside the allowlist is ever copied onto a report.
    feature_id_property = Column(String(100), nullable=True)
    label_property = Column(String(100), nullable=True)
    staff_properties = Column(JSON, nullable=True)
    available_properties = Column(JSON, nullable=True)
    feature_count = Column(Integer, nullable=True)
    features_imported_at = Column(DateTime(timezone=True), nullable=True)

    # Layers imported from ArcGIS (app/services/arcgis_import.py). The layer's
    # REST address, never a token: secured services are refreshed by hand
    # with a token given for that one request.
    source_url = Column(String(2048), nullable=True)
    source_synced_at = Column(DateTime(timezone=True), nullable=True)
    # Automatic sync: NULL/"off" (default), "daily" or "weekly". Public
    # services only. The change marker is the source's lastEditDate, or
    # count+max objectid where it publishes none. Status: "ok" (up to date),
    # "updated", "held" (a guardrail kept the old features; see the error),
    # or "error".
    source_sync = Column(String(10), nullable=True)
    source_last_edit = Column(String(100), nullable=True)
    source_checked_at = Column(DateTime(timezone=True), nullable=True)
    source_sync_status = Column(String(20), nullable=True)
    source_sync_error = Column(String(500), nullable=True)

    # Metadata
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


# "Reports in this parcel" is a containment query on gis_context
# (`gis_context @> '[{"layer_id": 3, "feature_key": "12-4"}]'`); jsonb_path_ops
# is the GIN opclass built for exactly @>. Declared here as well as in the
# migration so create_all installs and the reconciler get it too.
Index(
    "ix_service_requests_gis_context",
    ServiceRequest.gis_context,
    postgresql_using="gin",
    postgresql_ops={"gis_context": "jsonb_path_ops"},
)


class MapLayerFeature(Base):
    """One polygon of a table-backed map layer (a tax parcel, a zone).

    `geom` is stored repaired (ST_MakeValid) and as MultiPolygon, in WGS84,
    with a GIST index: "which parcels contain this report" is one ST_Covers
    probe per report. There is no second, simplified geometry: the staff map
    asks for features inside its viewport at parcel zoom and the server
    simplifies on the fly (ST_SimplifyPreserveTopology, capped per request),
    which keeps imports half the size and leaves nothing to go stale.

    `feature_key` is the stable identity across re-uploads -- the layer's ID
    property (PARCEL_ID, PIN) when it has one, else a hash of the geometry --
    and is what report history is keyed on. `id` changes on every re-upload.
    """

    __tablename__ = "map_layer_features"

    id = Column(Integer, primary_key=True)
    layer_id = Column(Integer, ForeignKey("map_layers.id", ondelete="CASCADE"), nullable=False)
    feature_key = Column(String(200), nullable=True)
    properties = Column(JSON().with_variant(JSONB(), "postgresql"), nullable=True)
    geom = Column(Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False), nullable=False)

    __table_args__ = (
        Index("ix_map_layer_features_layer_key", "layer_id", "feature_key"),
        Index("ix_map_layer_features_geom", "geom", postgresql_using="gist"),
    )


class CriticalFacility(Base):
    """A hospital, clinic, school, fire/police/ambulance station or nursing home.

    The town's whole set, refreshed weekly from OpenStreetMap in one query
    (app/services/critical_facilities.py), so the per-report "near critical
    infrastructure" check is a local distance and sends no resident location
    anywhere. `geom` is the real outline where OSM has one -- a campus
    polygon, not its centre -- so distance is measured to the edge.
    Replaced wholesale on each refresh; `id` means nothing across refreshes.
    """

    __tablename__ = "critical_facilities"

    id = Column(Integer, primary_key=True)
    osm_type = Column(String(10), nullable=False)
    osm_id = Column(BigInteger, nullable=False)
    kind = Column(String(32), nullable=False)
    name = Column(String(300), nullable=True)
    geom = Column(Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False), nullable=False)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_critical_facilities_geom", "geom", postgresql_using="gist"),
        Index("ix_critical_facilities_kind", "kind"),
    )


class CriticalFacilitiesStatus(Base):
    """One row: when the facility store last refreshed, what it holds, the last error.

    Read by the proactive health check. `refreshed_at` is the last successful
    swap; `attempted_at` moves on every try, so the two diverging is a refresh
    that keeps failing while the previous set stays in use.
    """

    __tablename__ = "critical_facilities_status"

    id = Column(Integer, primary_key=True)
    refreshed_at = Column(DateTime(timezone=True), nullable=True)
    attempted_at = Column(DateTime(timezone=True), nullable=True)
    counts = Column(JSON, nullable=True)
    source = Column(String(300), nullable=True)
    last_error = Column(Text, nullable=True)
    # When the current run of failures began; cleared on success.
    failing_since = Column(DateTime(timezone=True), nullable=True)


class ResearchAccessLog(Base):
    """Audit trail for research data access - tracks who downloaded what and when"""
    __tablename__ = "research_access_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    username = Column(String(100), nullable=False)
    
    # Action type: export_csv, export_geojson, query, view_analytics
    action = Column(String(50), nullable=False)
    
    # Query parameters used (filters, date range, etc.)
    parameters = Column(JSON)
    
    # Number of records accessed
    record_count = Column(Integer)
    
    # Whether fuzzed (privacy mode) or exact location was used
    privacy_mode = Column(String(20), default="fuzzed")  # fuzzed, exact

    # Where from. "Who downloaded the dataset" is only half an answer when the
    # account is shared or compromised — the address and client string are what
    # an investigation actually correlates against.
    ip_address = Column(String(45))  # IPv4 or IPv6
    user_agent = Column(String(500))

    # When
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationship
    user = relationship("User", backref="research_access_logs")


class AuditLog(Base):
    """Audit log of authentication events (features map to NIST 800-53 AU controls; not an assessment)"""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    
    # User info (nullable for failed login attempts where user doesn't exist)
    # No foreign key, and no relationship: user_id is hashed into the chain,
    # and deleting a user made the ORM null it on every entry they had
    # produced, which broke the chain (migration f6b8d0a2c4e7). The entry
    # outlives the account; username is kept beside it.
    user_id = Column(Integer, index=True)
    username = Column(String(100), index=True)  # Username attempted (even if failed)
    
    # Event classification
    event_type = Column(String(50), nullable=False, index=True)
    # Event types: login_success, login_failed, logout, session_expired,
    #              mfa_enrolled, mfa_disabled, password_changed, role_changed,
    #              account_locked, account_unlocked, token_refreshed
    
    # Event outcome
    success = Column(Boolean, nullable=False, index=True)
    failure_reason = Column(String(255))  # Why authentication failed
    
    # Request context
    ip_address = Column(String(45), index=True)  # IPv4 or IPv6
    user_agent = Column(String(500))  # Browser/client info
    
    # Session tracking
    session_id = Column(String(255), index=True)  # Auth0 session ID or JWT jti
    
    # Additional event details (flexible JSON for event-specific data)
    details = Column(JSON)
    # Examples:
    # - MFA type used (totp, sms, email)
    # - Role change: {"old_role": "staff", "new_role": "admin", "changed_by": "admin_user"}
    # - Password change method: {"method": "forgot_password", "reset_token_used": true}
    
    # Timestamps
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), index=True, nullable=False)
    
    # Tamper detection (hash of previous log entry for integrity chain)
    previous_hash = Column(String(64))  # SHA-256 of previous audit log
    entry_hash = Column(String(64))  # SHA-256 of this entry
    # 1 = written before the chain could be verified (its hash covers a
    # timestamp that was never stored); 2 = app/core/audit_chain. Existing
    # rows take the server default; new rows are set to 2 when sealed.
    chain_version = Column(Integer, nullable=False, server_default="1")
    # Commitment to ip_address/user_agent, which retention deletes at 90 days.
    # The salt is deleted with them; the digest stays in the chain.
    context_salt = Column(String(32))
    context_digest = Column(String(64))



class Translation(Base):
    """Database-cached translations to minimize API calls.
    
    Flow:
    1. Check database first for cached translation
    2. If not found, call Google Translate API
    3. Store result in database for future use
    """
    __tablename__ = "translations"

    id = Column(Integer, primary_key=True, index=True)
    
    # Source text (original English text)
    source_text = Column(Text, nullable=False, index=True)
    source_lang = Column(String(10), default="en", nullable=False)
    
    # Target language and translation
    target_lang = Column(String(10), nullable=False, index=True)
    translated_text = Column(Text, nullable=False)
    
    # Metadata
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Ensure unique translation per source/target combo
    __table_args__ = (
        # Create unique constraint on hash of source_text + target_lang combo
        # Using a generated column or application-level enforcement
        {"sqlite_autoincrement": True},
    )


class UptimeRecord(Base):
    """Records health check results over time for uptime monitoring dashboard."""
    __tablename__ = "uptime_records"

    id = Column(Integer, primary_key=True, index=True)
    service_name = Column(String(50), nullable=False, index=True)  # backend, frontend, db, auth0, etc.
    status = Column(String(20), nullable=False)  # healthy, degraded, down
    response_time_ms = Column(Integer)  # Response time in milliseconds
    error_message = Column(String(500))  # Error details if status is not healthy
    checked_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class IntegrationConfig(Base):
    """Connection settings for an external govtech platform (Accela, Esri ArcGIS, Tyler, etc.).

    Credentials are stored encrypted (Fernet via SECRET_KEY) as a JSON blob and
    only decrypted when a connector needs them.
    """
    __tablename__ = "integration_configs"

    id = Column(Integer, primary_key=True, index=True)
    platform = Column(String(50), nullable=False, index=True)  # accela, arcgis, tyler, open311, generic_rest (see integrations/registry.py)
    display_name = Column(String(100), nullable=False)
    enabled = Column(Boolean, default=False, nullable=False)

    # Non-secret settings: base_url, jurisdiction/agency ids, field & status mappings, share_pii flag
    config = Column(JSON, default={})

    # Encrypted JSON of secrets (api keys, client secrets, passwords)
    _credentials_encrypted = Column("credentials", Text)

    # push (Pinpoint -> platform), pull (platform -> Pinpoint), bidirectional
    sync_direction = Column(String(20), default="push", nullable=False)

    # Token authenticating inbound webhooks from this platform
    webhook_token = Column(String(64), unique=True, index=True)

    last_sync_at = Column(DateTime(timezone=True))
    last_sync_status = Column(String(20))  # success, error
    last_sync_error = Column(Text)

    # The vendor's own lookup lists, pulled down while we had their credentials.
    #
    # A mapping is a promise about codes that live in the *vendor's data* -- this
    # town's service codes, this layer's status domain -- and nothing published
    # anywhere says what they are. So the setup form asked an admin to type
    # them, and a typo is not an error: it is a status that silently never maps,
    # or a 422 on the first real report.
    #
    # Deliberately NOT inside `config`. Config is the admin-writable blob and
    # every key in it is allowlisted; this is server-written, refreshed from the
    # vendor, and must not be settable by the thing it exists to check.
    #
    # Shape: {"services": [{"code": .., "name": ..}], "statuses": [{"code": ..,
    # "name": ..}], ...} plus "_source" naming where each list came from, so a
    # card can say "your 14 ArcGIS status values" rather than "14 values".
    lookups_cache = Column(JSON, default=dict)
    lookups_fetched_at = Column(DateTime(timezone=True))

    # Who last looked at the mapping and said yes, and when.
    #
    # Distinct from "a mapping exists": an empty mapping that an admin
    # deliberately approved (this vendor's words happen to match ours) and one
    # nobody has ever opened look identical in the config blob, and only one of
    # them is a decision.
    mapping_approved_at = Column(DateTime(timezone=True))
    mapping_approved_by = Column(String(100))

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    @hybrid_property
    def credentials(self):
        """Decrypt credential JSON when accessing. Returns a dict."""
        if not self._credentials_encrypted:
            return {}
        try:
            from app.core.encryption import decrypt
            import json as _json
            return _json.loads(decrypt(self._credentials_encrypted))
        except Exception as exc:
            # Logged, because the two causes look identical from here and lead
            # somewhere completely different. A rotated SECRET_KEY makes every
            # integration's credentials undecryptable at once, and returning a
            # bare {} presented that as "someone deleted the credentials" -- so
            # the advice on screen became "go back and fill them in", which
            # overwrites the vault references and makes the damage permanent.
            #
            # The id and the exception type only. Never the ciphertext, and never
            # the exception's own text, which for a Fernet failure can quote the
            # token back.
            import logging
            logging.getLogger(__name__).error(
                "[Integrations] could not decrypt credentials for integration %s "
                "(%s). If SECRET_KEY was rotated, restore the previous key or "
                "re-enter these credentials deliberately.",
                self.id, type(exc).__name__,
            )
            return {}

    @credentials.setter
    def credentials(self, value):
        """Encrypt credential dict when setting."""
        if value:
            from app.core.encryption import encrypt
            import json as _json
            self._credentials_encrypted = encrypt(_json.dumps(value))
        else:
            self._credentials_encrypted = None


class IntegrationLink(Base):
    """Maps a local service request to its record on an external platform."""
    __tablename__ = "integration_links"

    id = Column(Integer, primary_key=True, index=True)
    integration_id = Column(Integer, ForeignKey("integration_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    service_request_id = Column(Integer, ForeignKey("service_requests.id", ondelete="CASCADE"), nullable=False, index=True)

    external_id = Column(String(200), nullable=False, index=True)
    external_status = Column(String(50))
    direction = Column(String(10), default="pushed")  # pushed (we created it there) or pulled (it originated there)

    last_pushed_at = Column(DateTime(timezone=True))
    last_pulled_at = Column(DateTime(timezone=True))
    sync_error = Column(Text)

    # External comment ids created by our pushes — skipped on pull to avoid echo
    pushed_comment_ids = Column(JSON, default=list)
    # How many media items have been pushed — lets photos added after the
    # initial push sync on a later run (push only media beyond this count).
    #
    # There was a `documents_pushed` boolean beside this, written on every push
    # and read by nothing. The count answers the same question and one more the
    # boolean could not: "three photos, all attached" and "no photos on this
    # report" were both simply True. Dropped in a7029676a2bc.
    documents_pushed_count = Column(Integer, default=0)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    integration = relationship("IntegrationConfig")
    service_request = relationship("ServiceRequest")


class IntegrationDeadLetter(Base):
    """An outbound sync that failed, kept until it succeeds or somebody says stop.

    A push that fails writes a row to `integration_sync_logs` and stops. The log
    is an audit trail -- nothing reads it back, nothing retries from it -- so the
    resident's report simply never reaches the county, and the only trace is a
    line in a drawer nobody opens. A vendor outage of twenty minutes silently
    costs the town every report filed during it.

    One row per (integration, operation, subject), so a report that fails four
    times is one item with `attempts = 4` rather than four items. `next_attempt_at`
    is the backoff; `resolved_at` closes it. A row is never deleted by the retry
    loop: it either succeeds, or it is still here for somebody to look at. Giving
    up quietly is the failure this table exists to prevent.

    `payload` deliberately holds no PII. Replay re-reads the ServiceRequest and
    rebuilds the outbound payload from scratch, so what is stored is the
    identifiers needed to find the work again -- not a copy of a resident's name
    and phone number sitting in a second table with its own retention story.
    """
    __tablename__ = "integration_dead_letters"

    id = Column(Integer, primary_key=True, index=True)
    integration_id = Column(Integer, ForeignKey("integration_configs.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    # push | push_status | push_comment | push_priority
    operation = Column(String(30), nullable=False)
    # The thing that failed to sync. A service request for push/push_status, a
    # comment for push_comment. Both cascade, so a deleted request takes its
    # backlog with it rather than leaving a row that can never be replayed.
    service_request_id = Column(Integer, ForeignKey("service_requests.id", ondelete="CASCADE"),
                                nullable=True, index=True)
    comment_id = Column(Integer, ForeignKey("request_comments.id", ondelete="CASCADE"),
                        nullable=True, index=True)
    # Non-PII context the replay needs and cannot re-derive: the status note on a
    # push_status, for instance.
    payload = Column(JSON, default=dict)

    attempts = Column(Integer, default=0, nullable=False)
    last_error = Column(Text)
    first_failed_at = Column(DateTime(timezone=True), server_default=func.now())
    last_attempt_at = Column(DateTime(timezone=True))
    next_attempt_at = Column(DateTime(timezone=True), index=True)

    # Set when the replay finally lands, or when an admin decides it should not.
    resolved_at = Column(DateTime(timezone=True), index=True)
    resolution = Column(String(20))          # succeeded | discarded
    resolved_by = Column(String(100))        # the admin, for a discard
    resolution_note = Column(Text)

    __table_args__ = (
        # One open item per piece of work. Without it the retry loop and the
        # push path race to insert on the same failure and the backlog counts
        # the same report twice.
        UniqueConstraint("integration_id", "operation", "service_request_id",
                         "comment_id", name="uq_dead_letter_subject"),
    )

    integration = relationship("IntegrationConfig")


class IntegrationSyncLog(Base):
    """Audit trail of sync operations against external platforms."""
    __tablename__ = "integration_sync_logs"

    id = Column(Integer, primary_key=True, index=True)
    integration_id = Column(Integer, ForeignKey("integration_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    operation = Column(String(30), nullable=False)  # test, push, push_status, pull, webhook
    status = Column(String(20), nullable=False)  # success, warning, error
    detail = Column(Text)
    request_count = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class ApiUsageRecord(Base):
    """Track API calls to external services for cost estimation and monitoring."""
    __tablename__ = "api_usage_records"

    id = Column(Integer, primary_key=True, index=True)
    service_name = Column(String(100), nullable=False, index=True)  # vertex_ai, translation, maps_geocode, maps_static, secret_manager, kms
    operation = Column(String(100))  # e.g., "analyze", "translate", "geocode", "reverse_geocode"
    
    # Usage metrics (different services use different metrics)
    tokens_input = Column(Integer, default=0)  # For AI services (Gemini)
    tokens_output = Column(Integer, default=0)  # For AI services (Gemini)
    characters = Column(Integer, default=0)  # For translation API
    api_calls = Column(Integer, default=1)  # Count of API calls (for per-call pricing)
    
    # Request context
    request_id = Column(String(50), index=True)  # Optional link to service_request_id
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)



class RoadSegment(Base):
    """A single stretch of road, used to answer "which road is this pin on".

    Road-based routing used to read a road name out of a reverse-geocoded
    address string. That answers "what is the nearest *address*", which is a
    different question: a corner lot's address belongs to the cross street, and
    a park's mailing address puts its street name on a pin sitting 30 m inside
    the park. Both wrongly BLOCKED residents from filing a report.

    Measuring distance to real centreline geometry answers the question that was
    actually being asked. Every road inside the boundary is stored, not only the
    ones a clerk assigned to a jurisdiction -- without the unlisted ones,
    "nearest road wins" is not a comparison. A pin 5 m from a residential street
    and 18 m from a county road must resolve to the residential street, and it
    can only do that if the residential street is in the table.
    """

    __tablename__ = "road_segments"

    id = Column(Integer, primary_key=True, index=True)

    # Identity in the upstream dataset. Clerk corrections key to this rather
    # than to `id`, so a full table swap on refresh cannot orphan them. Not
    # osm_way_id: the source may be a state NG911 layer (RCL_NGUID) or Census
    # TIGER (LINEARID) rather than OpenStreetMap.
    source_id = Column(String(40), nullable=False, index=True)
    source_feature_id = Column(String(120), nullable=False, index=True)

    name = Column(String(255), index=True)
    name_norm = Column(String(255), index=True)
    ref = Column(String(80))
    ref_norm = Column(String(80), index=True)
    highway_class = Column(String(40))

    # WGS84. Distances cast to geography at query time, which returns true
    # metres anywhere without picking a per-state projected SRID.
    geom = Column(Geometry(geometry_type="LINESTRING", srid=4326), nullable=False)

    updated_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("source_id", "source_feature_id", name="uq_road_segment_source"),
    )


class RoadDataStatus(Base):
    """One row: where this town's road data came from and how fresh it is.

    Read-only in admin System Health. Two timestamps matter and are easy to
    conflate: `fetched_at` is when we last pulled, `source_updated_at` is when
    the publisher last changed anything. Those diverging is the real signal --
    re-fetching unchanged data forever looks healthy while the county quietly
    stops maintaining the layer.
    """

    __tablename__ = "road_data_status"

    id = Column(Integer, primary_key=True)
    state_code = Column(String(2))
    source_id = Column(String(40))
    source_name = Column(String(255))
    endpoint = Column(String(500))
    segment_count = Column(Integer, default=0)
    fetched_at = Column(DateTime(timezone=True))
    source_updated_at = Column(DateTime(timezone=True))
    consecutive_failures = Column(Integer, default=0)
    last_error = Column(Text)
    # Corridor half-width in metres, per town: a dense borough with 8 m
    # rights-of-way and a rural township with wide shoulders want different
    # numbers, and it also has to absorb disagreement between the road data and
    # whatever basemap the resident is looking at.
    corridor_metres = Column(Integer, default=20)


class BlockedRequestLog(Base):
    """A resident who was redirected instead of filing.

    Deliberately NOT a ServiceRequest. A service request is something staff
    work: it appears in queues, feeds, exports and the public map. A blocked
    request was never filed and must appear in none of those. The town still
    needs the count -- twenty redirects a month on one road is either evidence
    for a conversation with the county or a sign the config is wrong.

    No name, no email, no description.
    """

    __tablename__ = "blocked_request_log"

    id = Column(Integer, primary_key=True)
    service_code = Column(String(50), index=True)
    service_name = Column(String(255))
    jurisdiction_name = Column(String(255), index=True)
    road_name = Column(String(255), index=True)
    # "road_based" (this road belongs to someone else) vs "category" (the whole
    # service is handled by an outside agency). Reported separately because they
    # mean different things to a clerk.
    block_type = Column(String(20), index=True)
    lat = Column(Float)
    long = Column(Float)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    # One row per portal visit (a resident choosing a category and placing a
    # pin), holding where that visit ENDED: the portal reports the pin showing
    # when the person leaves, goes back or contacts the agency, so dragging a
    # pin across three county roads is one redirect, and moving it onto a town
    # road and filing is none. Null for a refused submission (the API path).
    visit_id = Column(String(64), index=True)
    # How the visit ended: "left", "back", "contact" or "submit_refused".
    ended_by = Column(String(20))
    # The resident pressed one of the agency's phone, email or website links.
    contacted = Column(Boolean, nullable=False, server_default=sa_false(), default=False)
    contact_kind = Column(String(10))


class ConnectorHealth(Base):
    """Whether an integration is actually working, as opposed to configured.

    Every badge on the setup page answered "are the credentials stored", which
    is a question about our own database. A clerk reading a green tick assumes
    something stronger -- that reports are reaching the county, that emails are
    going out -- and those are the same colour right up until someone
    complains.

    The distinction that makes this useful is `last_success_at` versus
    `last_attempt_at`. A connector nobody has called in three weeks is not
    healthy, it is unknown, and a system that reports those identically is why
    an expired key gets discovered by a resident. Anything relying only on a
    manual Test button has the same problem: it proves the credential worked
    once, at a moment chosen by the person least likely to be surprised.

    One row per connector, updated in place. This is operational state, not
    history -- the audit log is where "what happened" lives, and keeping a row
    per call here would grow without bound for no benefit.
    """

    __tablename__ = "connector_health"

    id = Column(Integer, primary_key=True)

    # "ai", "maps", "identity", "translation", "email", "sms", "govtech:accela".
    # Free-form rather than an enum so a new connector reports health without a
    # migration -- the cost of an enum here is that the newest integration, the
    # one most likely to be misconfigured, is the one that cannot report.
    connector = Column(String(64), nullable=False, unique=True, index=True)
    provider = Column(String(64))

    last_attempt_at = Column(DateTime(timezone=True))
    last_success_at = Column(DateTime(timezone=True))
    last_error_at = Column(DateTime(timezone=True))

    # The provider's own message, truncated. Generic text ("request failed")
    # sends a clerk to us; "SES is in sandbox mode" or "21608: unverified
    # number" sends them to the actual fix.
    last_error = Column(Text)

    # Reset to zero on success. Drives the difference between a blip and an
    # outage without needing per-call history.
    consecutive_failures = Column(Integer, default=0, nullable=False)

    # Counted since first use. Cheap, and answers "is this connector used at
    # all", which decides whether a failure matters today.
    total_successes = Column(Integer, default=0, nullable=False)
    total_failures = Column(Integer, default=0, nullable=False)

    # What the last alert email said about this connector, and when.
    #
    # Without these the daily sweep would either say nothing -- which is what
    # it did, so a broken connector waited for someone to open the settings
    # page -- or say the same thing every morning until it was filtered into a
    # folder, taking the one that mattered with it. Null means nothing has been
    # announced, which is also what a recovery resets it to.
    alerted_level = Column(String(16))
    alerted_at = Column(DateTime(timezone=True))

    # "I know, stop emailing me about it."
    #
    # Silences the alert, never the badge. A connector whose card went quiet
    # along with its email would be the precise failure this whole subsystem
    # exists to catch, so the card stays red and says it is muted and until
    # when. The level is recorded alongside the deadline because muting is
    # consent to a known problem, not to whatever that problem becomes: an
    # at-risk connector that goes fully down is new information and breaks
    # through.
    alert_muted_until = Column(DateTime(timezone=True))
    alert_muted_level = Column(String(16))

    # What the last check actually said, whichever way it went.
    #
    # A failure kept its message in `last_error`; a success kept nothing but a
    # timestamp. So "Twilio credentials accepted, nothing was sent" or "SES
    # reachable, 12 of 50,000 sent today" was shown once and gone on reload,
    # leaving a card that says "checked 6 hours ago" and cannot say what it
    # found. The evidence is the useful part.
    last_result = Column(Text)

    # False when the provider cannot be checked from here at all -- a generic
    # HTTP SMS gateway needs a real message sent. Stored, because otherwise
    # that answer lives only in the browser session that ran the test and the
    # card reverts to "not checked yet" on reload, inviting somebody to press
    # a button that can never succeed.
    #
    # Deliberately not a status: it is not healthy, not broken, and not
    # unknown, and folding it into any of those loses the distinction.
    verifiable = Column(Boolean)

    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ClientErrorLog(Base):
    """A crash in someone's browser, kept where an administrator can see it.

    These were only ever written to the application log. That is fine if a
    Sentry DSN is configured and somebody watches it; for a self-hosted town it
    means the error screen says "reported" and the report goes into a container
    log that nobody will ever read, and that is rotated away in days.

    So they are persisted and shown in the admin console. Bounded on write --
    see prune_client_errors -- because this is written by an endpoint the public
    can reach and unbounded growth would be a denial-of-service with extra
    steps.

    Deliberately no user id and no request body: a crash report needs the stack
    and the route, not who was looking at what. `url` is stored because the
    route is most of the diagnosis, and it is already visible in the access log.
    """

    __tablename__ = "client_error_log"

    id = Column(Integer, primary_key=True)
    kind = Column(String(64))                      # react_error_boundary | window_error | ...
    message = Column(Text, nullable=False)
    stack = Column(Text)
    component_stack = Column(Text)
    url = Column(String(500))
    user_agent = Column(String(300))

    # Identical crashes collapse onto one row with a count. A render loop
    # produces hundreds of the same error, and a list of hundreds of identical
    # rows hides every other fault on the page.
    fingerprint = Column(String(64), index=True)
    occurrences = Column(Integer, default=1, nullable=False)

    first_seen_at = Column(DateTime(timezone=True), server_default=func.now())
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class ScreenedPhoto(Base):
    """A photo already moderated and blurred, waiting for the report it belongs to.

    Why this table exists
    ---------------------
    Screening runs against Google Vision, and Vision is a network round trip. It
    used to happen inside the create-request POST, so a resident who attached a
    photo pressed Submit and then watched a generic spinner for as long as the
    upload and the annotate took -- on a phone, with a 6MB photo, long enough
    that the form reads as broken and people press Submit again.

    Nothing about that work needs to happen at submit time. The photo is chosen
    minutes earlier, while the resident is still typing the description and
    dragging the pin. So the portal uploads and screens it *then*, in the
    background, and by the time Submit is pressed the answer is already known
    and the POST carries a handle instead of six megabytes of base64.

    What is stored
    --------------
    The REDACTED bytes, and only those. The blur is destructive and is applied
    before this row is written, exactly as it is on the inline path -- see
    image_redaction's module docstring for why there is deliberately no
    unredacted original anywhere in the system. A photo that came back blocked
    or unverifiable stores no bytes at all.

    Lifetime
    --------
    Short. A handle is minted at photo-pick time and spent at submit time,
    usually within a couple of minutes; `expires_at` gives it an hour, which is
    a generous form-filling session. Rows are deleted when spent and reaped
    hourly when they are not, because this table is resident-writable and every
    row is a full-size image sitting in the database.
    """

    __tablename__ = "screened_photos"

    id = Column(Integer, primary_key=True)

    # The opaque handle the client holds. 32 random bytes, urlsafe-base64, so it
    # cannot be guessed and cannot be walked -- possession of the token is the
    # only authorisation, because the resident who uploaded the photo has no
    # account to authenticate as.
    token = Column(String(64), unique=True, nullable=False, index=True)

    # ready | blocked | needs_review
    #   ready         screened clean; `media` holds the redacted photo
    #   blocked       SafeSearch says explicit; `media` is NULL and the resident
    #                 was told at pick time that the photo cannot be used
    #   needs_review  the screen could not be completed; `media` is NULL and the
    #                 raw bytes were never persisted, so the client must resend
    #                 them with the report and take the inline path
    verdict = Column(String(20), nullable=False, default="ready")
    reason = Column(String(64), default="")

    media = Column(Text)                      # redacted data URI, or NULL
    faces = Column(Integer, default=0, nullable=False)
    plates = Column(Integer, default=0, nullable=False)
    # The "made with AI" marker the upload carried (photo_provenance), read
    # before the metadata was stripped -- the stored bytes no longer have it.
    provenance = Column(JSON)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)


class Open311ApiKey(Base):
    """A key a third-party Open311 client presents as `api_key` on POST requests.json.

    Only a SHA-256 hash of the key is stored. The plaintext is shown to the
    administrator once, in the response that creates it, and is unrecoverable
    afterwards: a lost key is revoked and replaced, never looked up. The first
    eight characters (`key_prefix`) are kept for two reasons only -- an admin
    telling keys apart in a list, and narrowing the lookup before the
    constant-time hash comparison (see services/open311_keys.py).

    Revocation is a timestamp, not a delete, so the audit trail and the
    "which integrator filed this" note on each report keep pointing at a row.
    """

    __tablename__ = "open311_api_keys"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)            # who it is for, e.g. "SeeClickFix"
    contact_email = Column(String(254), nullable=False)   # the integrator's contact, not a resident's
    key_prefix = Column(String(16), nullable=False, index=True)
    key_hash = Column(String(64), nullable=False, unique=True)
    # Requests per minute for this key. NULL means the default in open311_keys.
    rate_limit_per_minute = Column(Integer, nullable=True)
    created_by = Column(String(100))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by = Column(String(100), nullable=True)
    # May this key list the town's shared reports (GET partner/requests)? Off
    # for every key unless the admin who issues it says so; a key that only
    # files reports cannot read anything.
    can_read_shared = Column(Boolean, nullable=False, default=False, server_default="false")


class Open311Settings(Base):
    """How the public Open311 interface behaves. One row; absent means defaults.

    Its own table rather than columns on system_settings so the Open311 switches
    are read and audited in one place and no settings form elsewhere can save
    over them by round-tripping a stale copy.
    """

    __tablename__ = "open311_settings"

    id = Column(Integer, primary_key=True)
    # OFF by default: POST requests.json needs a valid api_key. A town that
    # wants the old open behaviour turns this on, and the change is audited.
    allow_anonymous_submissions = Column(Boolean, nullable=False, default=False, server_default="false")
    # When set, a jurisdiction_id sent by a client must equal it. NULL accepts
    # any (or none), which is what a single-jurisdiction deployment needs.
    jurisdiction_id = Column(String(100), nullable=True)
    # Whether partners holding a read key (a county front door, a regional
    # dashboard) may list this town's public reports. The town's choice, OFF
    # by default; turning it off takes effect on the partner's next request.
    share_with_partners = Column(Boolean, nullable=False, default=False, server_default="false")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    updated_by = Column(String(100), nullable=True)


# ---------------------------------------------------------------------------
# Secure upgrades, Phase 3 (docs/design/secure-upgrades.md section 4).
#
# The app records requests; the host-side updater (updater/) is the only thing
# that executes them. It polls /api/internal/updater/* over loopback with a
# per-instance token, claims approved requests, reports each step and the
# outcome, and publishes the release list it verified. Nothing here can pull
# an image or restart a container.
# ---------------------------------------------------------------------------


class UpgradeRequest(Base):
    """One upgrade, rollback or restart an admin asked the updater to run.

    status:
      pending_approval  waiting for a second admin (two-person approval on)
      approved          ready for the updater; it claims it once scheduled_for passes
      claimed           an updater took it (exactly one claim wins)
      running           the first step has been reported
      succeeded | failed | rolled_back | refused | needs_approval
                        terminal outcomes reported by the updater; needs_approval
                        means a destructive migration was held and the old
                        version is still serving -- file a new request with
                        allow_destructive to go ahead
      cancelled         an admin cancelled it before it was claimed
    """

    __tablename__ = "upgrade_requests"

    id = Column(Integer, primary_key=True)
    action = Column(String(16), nullable=False)               # upgrade | rollback | restart
    target_tag = Column(String(128), nullable=True)           # release tag; NULL for rollback/restart
    reason = Column(Text, nullable=False)
    requested_by = Column(String(100), nullable=False)
    requested_by_id = Column(Integer, nullable=True)
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    scheduled_for = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(24), nullable=False, default="pending_approval", index=True)
    approved_by = Column(String(100), nullable=True)
    approved_by_id = Column(Integer, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_by = Column(String(100), nullable=True)
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    # Server time of the last claim/step/outcome report: the lease clock. An
    # in-flight request silent for longer than its lease becomes failed
    # (services/upgrades.expire_stale).
    last_report_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    # The updater's own outcome word (succeeded, rolled_back, migration_failed...)
    # next to the coarser status, and its one-line summary.
    outcome = Column(String(32), nullable=True)
    outcome_summary = Column(Text, nullable=True)
    # A destructive migration needs its own explicit, admin-confirmed yes.
    allow_destructive = Column(Boolean, nullable=False, default=False, server_default="false")


class UpgradeRequestStep(Base):
    """One step the updater reported for a request (preflight, backup, ...)."""

    __tablename__ = "upgrade_request_steps"

    id = Column(Integer, primary_key=True)
    request_id = Column(Integer, ForeignKey("upgrade_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    step = Column(String(64), nullable=False)
    status = Column(String(24), nullable=False)
    detail = Column(Text, nullable=True)
    at = Column(DateTime(timezone=True), server_default=func.now())


class UpdaterToken(Base):
    """The credential the host updater presents on /api/internal/updater/*.

    Same storage rule as Open311ApiKey: only a SHA-256 hash and an 8-character
    prefix are kept; the plaintext is shown once, at creation.
    """

    __tablename__ = "updater_tokens"

    id = Column(Integer, primary_key=True)
    label = Column(String(100), nullable=True)
    token_prefix = Column(String(16), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    created_by = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by = Column(String(100), nullable=True)


class UpdaterRelease(Base):
    """The release list the updater last reported (replaced on every report).

    The app never calls GitHub or GitLab itself: what an admin can pick from is
    exactly what the updater resolved and verified.
    """

    __tablename__ = "updater_releases"

    id = Column(Integer, primary_key=True)
    tag = Column(String(128), nullable=False, unique=True)
    version = Column(String(64), nullable=True)
    name = Column(String(200), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    notes = Column(Text, nullable=True)
    url = Column(String(500), nullable=True)
    prerelease = Column(Boolean, nullable=False, default=False, server_default="false")
    # NULL means "not checked" (the updater verifies the newest few only).
    signature_verified = Column(Boolean, nullable=True)
    gate_passed = Column(Boolean, nullable=True)
    attested = Column(Boolean, nullable=True)
    db_revision = Column(String(64), nullable=True)
    min_db_revision = Column(String(64), nullable=True)
    compatible_with_this_instance = Column(Boolean, nullable=True)
    compatibility_detail = Column(Text, nullable=True)
    backend_digest = Column(String(80), nullable=True)
    frontend_digest = Column(String(80), nullable=True)
    # features | fixes | security | critical-security, from the signed images;
    # NULL when the release has none or its signature was not verified.
    release_type = Column(String(32), nullable=True)
    reported_at = Column(DateTime(timezone=True), server_default=func.now())


class UpdaterSettings(Base):
    """Upgrade policy and what the updater last said. One row; absent = defaults.

    Its own table, like Open311Settings, so no other settings form can save
    over the approval switch by round-tripping a stale copy.
    """

    __tablename__ = "updater_settings"

    id = Column(Integer, primary_key=True)
    # ON by default: a request needs an admin other than the requester.
    require_two_person_approval = Column(Boolean, nullable=False, default=True, server_default="true")
    updater_last_seen_at = Column(DateTime(timezone=True), nullable=True)
    updater_version = Column(String(32), nullable=True)
    # What the updater says this instance runs: {version, backend, frontend}
    # image references by digest, from its release.lock.
    current_report = Column(JSON, nullable=True)
    # Tags of security releases the admins were emailed about (each once).
    security_emailed = Column(JSON, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    updated_by = Column(String(100), nullable=True)
