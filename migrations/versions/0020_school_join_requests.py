"""Store school council applications separately from public ideas."""
import sqlalchemy as sa
from alembic import op

revision = "0020_school_join_requests"
down_revision = "0019_school_website_assets"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_join_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("first_name", sa.String(60), nullable=False),
        sa.Column("last_name", sa.String(60), nullable=False),
        sa.Column("school_class", sa.String(16), nullable=False),
        sa.Column("username", sa.String(33), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_school_join_requests_org_id", "school_join_requests", ["organization_id", "id"])


def downgrade():
    op.drop_table("school_join_requests")
