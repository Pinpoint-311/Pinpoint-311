"""Photo AI markers on pick-time handles; access for people tagged on a request

screened_photos.provenance -- the "made with AI" marker an upload carried
(services/photo_provenance.py), read before the metadata is stripped and
carried to the report when the handle is spent.

request_access_grants -- a user or department tagged with @ in an internal
note, who can then open that request outside their own department.

Expand: one nullable column and one new table. The previous build ignores both.

Revision ID: d1f3a5b7c9e2
Revises: c0e2a4b6d8f1
"""
import sqlalchemy as sa
from alembic import op

revision = "d1f3a5b7c9e2"
down_revision = "c0e2a4b6d8f1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("screened_photos", sa.Column("provenance", sa.JSON(), nullable=True))
    op.create_table(
        "request_access_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("service_request_id", sa.Integer(),
                  sa.ForeignKey("service_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("department_id", sa.Integer(),
                  sa.ForeignKey("departments.id", ondelete="CASCADE")),
        sa.Column("comment_id", sa.Integer(),
                  sa.ForeignKey("request_comments.id", ondelete="SET NULL")),
        sa.Column("granted_by", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("(user_id IS NULL) <> (department_id IS NULL)",
                           name="ck_request_access_grants_one_target"),
    )
    op.create_index("ix_request_access_grants_service_request_id",
                    "request_access_grants", ["service_request_id"])
    op.create_index("ix_request_access_grants_user_id", "request_access_grants", ["user_id"])
    op.create_index("ix_request_access_grants_department_id",
                    "request_access_grants", ["department_id"])


def downgrade():
    op.drop_table("request_access_grants")
    op.drop_column("screened_photos", "provenance")
