"""Moderated enrollment through organization invite links."""
import sqlalchemy as sa
from alembic import op

revision = "0021_enrollment_links"
down_revision = "0020_school_join_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "enrollment_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False),
        sa.Column("use_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("id", "organization_id", name="uq_enrollment_link_tenant"),
        sa.CheckConstraint("max_uses > 0 AND use_count BETWEEN 0 AND max_uses", name="ck_enrollment_link_uses"),
    )
    op.create_index("ix_enrollment_links_organization_id", "enrollment_links", ["organization_id"])
    op.create_table(
        "enrollment_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("link_id", sa.Integer(), nullable=False),
        sa.Column("position_id", sa.Integer(), nullable=False),
        sa.Column("browser_hash", sa.String(64), nullable=False),
        sa.Column("first_name", sa.String(80), nullable=False),
        sa.Column("last_name", sa.String(80), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("login", sa.String(64), nullable=True, unique=True),
        sa.Column("activation_deadline", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["link_id", "organization_id"], ["enrollment_links.id", "enrollment_links.organization_id"], ondelete="CASCADE", name="fk_enrollment_request_link"),
        sa.ForeignKeyConstraint(["position_id", "organization_id"], ["council_positions.id", "council_positions.organization_id"], ondelete="CASCADE", name="fk_enrollment_request_position"),
        sa.UniqueConstraint("link_id", "browser_hash", name="uq_enrollment_request_browser"),
        sa.CheckConstraint("status IN ('pending','approved','rejected','activated')", name="ck_enrollment_request_status"),
    )
    op.create_index("ix_enrollment_requests_organization_id", "enrollment_requests", ["organization_id"])


def downgrade():
    op.drop_table("enrollment_requests")
    op.drop_table("enrollment_links")
