"""service_requests.resident_phone_index: Resident history by phone number

A keyed fingerprint of the normalised phone number, beside the email and name
ones, so staff can find a resident's reports by phone the way they can by
email -- including phone-in reports, which have no email. Filled only while the
town has Resident history on (core/resident_index.maintain); NULL otherwise.

Expand: one nullable column and its index. The previous build ignores it.

Revision ID: b8d0f2a4c6e9
Revises: a7c9e1b3d5f8
"""
import sqlalchemy as sa
from alembic import op

revision = "b8d0f2a4c6e9"
down_revision = "a7c9e1b3d5f8"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("service_requests", sa.Column("resident_phone_index", sa.String(64), nullable=True))
    op.create_index("ix_service_requests_resident_phone_index", "service_requests", ["resident_phone_index"])


def downgrade():
    op.drop_index("ix_service_requests_resident_phone_index", table_name="service_requests")
    op.drop_column("service_requests", "resident_phone_index")
