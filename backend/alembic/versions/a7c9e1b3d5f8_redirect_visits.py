"""blocked_request_log: one row per portal visit, and whether they contacted the agency

Redirects were counted only when a submission was refused, but the portal shows
the redirect as soon as a pin lands on another agency's road and never lets the
resident submit, so nothing was ever counted. The portal now reports where each
visit ended; these columns hold that (see models.BlockedRequestLog).

Expand: nullable columns and one with a server default. The previous build
ignores them.

Revision ID: a7c9e1b3d5f8
Revises: f6b8d0a2c4e7
"""
import sqlalchemy as sa
from alembic import op

revision = "a7c9e1b3d5f8"
down_revision = "f6b8d0a2c4e7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("blocked_request_log", sa.Column("visit_id", sa.String(64), nullable=True))
    op.add_column("blocked_request_log", sa.Column("ended_by", sa.String(20), nullable=True))
    op.add_column("blocked_request_log", sa.Column(
        "contacted", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("blocked_request_log", sa.Column("contact_kind", sa.String(10), nullable=True))
    op.create_index("ix_blocked_request_log_visit_id", "blocked_request_log", ["visit_id"])


def downgrade():
    op.drop_index("ix_blocked_request_log_visit_id", table_name="blocked_request_log")
    for col in ("contact_kind", "contacted", "ended_by", "visit_id"):
        op.drop_column("blocked_request_log", col)
