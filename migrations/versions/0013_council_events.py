"""Add council events and their registrations."""
from alembic import op
import sqlalchemy as sa

revision = "0013_council_events"
down_revision = "0012_council"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "council_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("registration_open", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("id", "organization_id", name="uq_council_event_tenant"),
    )
    op.create_index("ix_council_events_org_start", "council_events", ["organization_id", "starts_at"])
    op.create_table(
        "council_event_registrations",
        sa.Column("event_id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id", "organization_id"], ["council_events.id", "council_events.organization_id"],
            name="fk_event_registration_event", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "organization_id"], ["memberships.user_id", "memberships.organization_id"],
            name="fk_event_registration_member", ondelete="CASCADE",
        ),
    )
    op.create_index("ix_event_registration_member", "council_event_registrations", ["user_id", "organization_id"])


def downgrade():
    op.drop_table("council_event_registrations")
    op.drop_table("council_events")
