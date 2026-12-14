"""Add public idea intake and private council review."""
from alembic import op
import sqlalchemy as sa

revision = "0014_public_ideas"
down_revision = "0013_council_events"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("organizations", sa.Column("public_ideas_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "public_ideas",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("task_id", sa.Integer(), unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("id", "organization_id", name="uq_public_idea_tenant"),
        sa.ForeignKeyConstraint(
            ["task_id", "organization_id"], ["tasks.id", "tasks.organization_id"], name="fk_public_idea_task_tenant",
        ),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name="ck_public_idea_status"),
    )
    op.create_index("ix_public_ideas_org_status", "public_ideas", ["organization_id", "status"])
    op.create_table(
        "public_idea_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("idea_id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("body", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["idea_id", "organization_id"], ["public_ideas.id", "public_ideas.organization_id"],
            name="fk_public_idea_comment_tenant", ondelete="CASCADE",
        ),
    )
    op.create_index("ix_public_idea_comments_idea_id", "public_idea_comments", ["idea_id"])


def downgrade():
    op.drop_table("public_idea_comments")
    op.drop_table("public_ideas")
    op.drop_column("organizations", "public_ideas_enabled")
