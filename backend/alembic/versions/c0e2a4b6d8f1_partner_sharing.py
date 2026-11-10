"""Partner sharing: a town's switch, and a read permission on Open311 keys

open311_settings.share_with_partners -- whether the town lets partners with a
read key (a county front door, a regional dashboard) list its public reports.
Off unless an admin turns it on.

open311_api_keys.can_read_shared -- whether a key may read that list at all.
Keys issued before this exist only to file reports and keep that meaning.

Expand: two boolean columns with server defaults of false. The previous build
ignores them.

Revision ID: c0e2a4b6d8f1
Revises: b8d0f2a4c6e9
"""
import sqlalchemy as sa
from alembic import op

revision = "c0e2a4b6d8f1"
down_revision = "b8d0f2a4c6e9"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("open311_settings", sa.Column(
        "share_with_partners", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("open311_api_keys", sa.Column(
        "can_read_shared", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("open311_api_keys", "can_read_shared")
    op.drop_column("open311_settings", "share_with_partners")
