"""Release types: what each reported release is, and which ones admins heard about

updater_releases.release_type -- features, fixes, security or
critical-security, read by the updater from the signed images
(org.pinpoint311.app.release_type, set from the release tag's message).

updater_settings.security_emailed -- tags of security releases the admins were
already emailed about, so each one is announced once.

Expand: two nullable columns. The previous build ignores both, and this one
checks app/db/schema_features before using them.

Revision ID: e2a4c6e8f0b3
Revises: d1f3a5b7c9e2
"""
import sqlalchemy as sa
from alembic import op

revision = "e2a4c6e8f0b3"
down_revision = "d1f3a5b7c9e2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("updater_releases", sa.Column("release_type", sa.String(32), nullable=True))
    op.add_column("updater_settings", sa.Column("security_emailed", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("updater_settings", "security_emailed")
    op.drop_column("updater_releases", "release_type")
