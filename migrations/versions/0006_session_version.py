"""Account-wide session revocation."""
from alembic import op
import sqlalchemy as sa

revision = "0006_session_version"
down_revision = "0005_inbox"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("users", sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))

def downgrade():
    with op.batch_alter_table("users") as batch:
        batch.drop_column("session_version")
