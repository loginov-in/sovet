"""Invalidate legacy email tokens."""
from alembic import op
revision = "0008_code_identity"
down_revision = "0007_identity_audit"
branch_labels = None
depends_on = None

def upgrade():
    op.execute("DELETE FROM account_tokens")

def downgrade():
    pass
