"""Track pending operator-assisted password recovery requests."""
import sqlalchemy as sa
from alembic import op

revision = "0017_password_reset_requests"
down_revision = "0016_mobile_api"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "password_reset_requests",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_password_reset_requests_created_at", "password_reset_requests", ["created_at"])


def downgrade():
    op.drop_index("ix_password_reset_requests_created_at", table_name="password_reset_requests")
    op.drop_table("password_reset_requests")
