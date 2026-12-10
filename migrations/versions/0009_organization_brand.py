"""Organization type and independent logo."""
from alembic import op
import sqlalchemy as sa

revision = "0009_organization_brand"
down_revision = "0008_code_identity"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("organizations", sa.Column("kind", sa.String(20), nullable=False, server_default="school"))
    op.create_table("organization_logos",
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("data", sa.LargeBinary(), nullable=False))

def downgrade():
    op.drop_table("organization_logos")
    with op.batch_alter_table("organizations") as batch:
        batch.drop_column("kind")
