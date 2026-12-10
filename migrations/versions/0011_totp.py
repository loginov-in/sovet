"""Encrypted TOTP and single-use recovery codes."""
from alembic import op
import sqlalchemy as sa
revision = "0011_totp"
down_revision = "0010_passkeys"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("totp_factors",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("encrypted_secret", sa.LargeBinary(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_step", sa.BigInteger(), nullable=False))
    op.create_table("recovery_codes",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False))
    op.create_index("ix_recovery_codes_user_id", "recovery_codes", ["user_id"])

def downgrade():
    op.drop_table("recovery_codes")
    op.drop_table("totp_factors")
