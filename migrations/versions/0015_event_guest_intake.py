"""Add optional event deadlines and guest applications."""
import sqlalchemy as sa
from alembic import op

revision = "0015_event_guest_intake"
down_revision = "0014_public_ideas"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("council_events", sa.Column("registration_until", sa.DateTime(timezone=True)))
    op.add_column("council_events", sa.Column("guest_link", sa.String(48)))
    op.create_index("ix_council_events_guest_link", "council_events", ["guest_link"], unique=True)
    op.create_table(
        "council_event_guests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("browser_key", sa.String(48), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id", "organization_id"], ["council_events.id", "council_events.organization_id"],
            name="fk_event_guest_tenant", ondelete="CASCADE",
        ),
        sa.UniqueConstraint("event_id", "browser_key", name="uq_event_guest_browser"),
        sa.CheckConstraint("status IN ('pending', 'confirmed', 'declined')", name="ck_event_guest_status"),
    )


def downgrade():
    op.drop_table("council_event_guests")
    op.drop_index("ix_council_events_guest_link", table_name="council_events")
    with op.batch_alter_table("council_events") as batch:
        batch.drop_column("guest_link")
        batch.drop_column("registration_until")
