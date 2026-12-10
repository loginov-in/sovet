"""SOVET ID passkey credentials and single-use challenges."""
from alembic import op
import sqlalchemy as sa

revision = "0010_passkeys"
down_revision = "0009_organization_brand"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("passkeys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("credential_id", sa.LargeBinary(), nullable=False, unique=True),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_passkeys_user_id", "passkeys", ["user_id"])
    op.create_table("passkey_challenges",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(12), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False))

def downgrade():
    op.drop_table("passkey_challenges")
    op.drop_table("passkeys")
