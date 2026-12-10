"""Personal profiles and sanitized avatars."""
from alembic import op
import sqlalchemy as sa

revision = "0004_profiles"
down_revision = "0003_tasks_boards"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("first_name", sa.String(80), nullable=False, server_default=""))
    op.add_column("users", sa.Column("last_name", sa.String(80), nullable=False, server_default=""))
    op.create_table("user_avatars",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("data", sa.LargeBinary(), nullable=False))


def downgrade():
    op.drop_table("user_avatars")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("last_name")
        batch.drop_column("first_name")
