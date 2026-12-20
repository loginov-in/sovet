"""Add tenant-scoped storage for school photos and short videos."""
import sqlalchemy as sa
from alembic import op

revision = "0019_school_website_assets"
down_revision = "0018_school_website"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_website_assets",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(5), nullable=False),
        sa.Column("mime", sa.String(24), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_school_website_assets_organization_id", "school_website_assets", ["organization_id"])


def downgrade():
    op.drop_table("school_website_assets")
