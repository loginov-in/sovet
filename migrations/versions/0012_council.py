"""Tenant-scoped council structure."""
from alembic import op
import sqlalchemy as sa
revision = "0012_council"
down_revision = "0011_totp"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("council_configs",
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("template", sa.String(20), nullable=False))
    op.create_table("council_units",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.UniqueConstraint("organization_id", "name", name="uq_council_unit_name"),
        sa.UniqueConstraint("id", "organization_id", name="uq_council_unit_tenant"))
    op.create_table("council_positions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.ForeignKeyConstraint(["unit_id","organization_id"], ["council_units.id","council_units.organization_id"], ondelete="CASCADE", name="fk_position_unit_tenant"),
        sa.UniqueConstraint("unit_id","name", name="uq_council_position_name"),
        sa.UniqueConstraint("id","organization_id", name="uq_council_position_tenant"))
    op.create_table("council_assignments",
        sa.Column("position_id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["position_id","organization_id"], ["council_positions.id","council_positions.organization_id"], ondelete="CASCADE", name="fk_council_assignment_position"),
        sa.ForeignKeyConstraint(["user_id","organization_id"], ["memberships.user_id","memberships.organization_id"], ondelete="CASCADE", name="fk_council_assignment_member"))

def downgrade():
    for table in ("council_assignments","council_positions","council_units","council_configs"):
        op.drop_table(table)
