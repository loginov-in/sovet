"""Add short-lived mobile authorization codes and access sessions."""
import sqlalchemy as sa
from alembic import op

revision = "0016_mobile_api"
down_revision = "0015_event_guest_intake"
branch_labels = None
depends_on = None


def upgrade():
    for table, extra in (
        ("mobile_authorization_codes", (
            sa.Column("redirect_uri", sa.String(500), nullable=False),
            sa.Column("code_challenge", sa.String(43), nullable=False),
        )),
        ("mobile_access_tokens", ()),
    ):
        op.create_table(
            table,
            sa.Column("digest", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("session_version", sa.Integer(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            *extra,
        )
        op.create_index(f"ix_{table}_expires_at", table, ["expires_at"])


def downgrade():
    for table in ("mobile_access_tokens", "mobile_authorization_codes"):
        op.drop_index(f"ix_{table}_expires_at", table_name=table)
        op.drop_table(table)
