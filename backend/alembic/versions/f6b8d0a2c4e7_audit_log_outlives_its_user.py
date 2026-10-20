"""audit_logs.user_id no longer references users: deleting a user broke the chain

audit_logs.user_id is inside each entry's hash (app/core/audit_chain.py). The
ORM relationship AuditLog.user (backref User.audit_logs) made SQLAlchemy set
user_id to NULL on every entry a user had produced when that user was deleted,
so deleting any account that had ever signed in rewrote hashed rows and the
integrity check reported "Chain broken". The relationship is gone; this drops
the foreign key, without which the delete would now fail instead. An audit
entry outlives the account it describes: it keeps the id and the username.

Expand: dropping a constraint loses no data, and the previous build runs
unchanged on this schema.

Revision ID: f6b8d0a2c4e7
Revises: e3a5c7d9f1b2
"""
import sqlalchemy as sa
from alembic import op

revision = "f6b8d0a2c4e7"
down_revision = "e3a5c7d9f1b2"
branch_labels = None
depends_on = None

FK = "audit_logs_user_id_fkey"


def _has_fk(bind) -> bool:
    return any(fk.get("name") == FK for fk in sa.inspect(bind).get_foreign_keys("audit_logs"))


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql" and _has_fk(bind):
        op.drop_constraint(FK, "audit_logs", type_="foreignkey")


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql" and not _has_fk(bind):
        # Fails if entries for since-deleted users exist; those must not be
        # rewritten to make it pass.
        op.create_foreign_key(FK, "audit_logs", "users", ["user_id"], ["id"])
