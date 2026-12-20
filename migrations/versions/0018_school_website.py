"""Add draft and published versions of the school website."""
import sqlalchemy as sa
from alembic import op

revision = "0018_school_website"
down_revision = "0017_password_reset_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_websites",
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("draft", sa.JSON(), nullable=False),
        sa.Column("published", sa.JSON(), nullable=True),
        sa.Column("revision", sa.String(32), nullable=False),
    )


def downgrade():
    op.drop_table("school_websites")
