"""Approvals, decision history and personal notifications."""
from alembic import op
import sqlalchemy as sa

revision = "0005_inbox"
down_revision = "0004_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("approvals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("id", "organization_id", name="uq_approval_tenant"),
        sa.CheckConstraint("kind IN ('event','initiative')", name="ck_approval_kind"),
        sa.CheckConstraint("status IN ('pending','approved','revision','rejected')", name="ck_approval_status"))
    op.create_index("ix_approvals_organization_id", "approvals", ["organization_id"])
    op.create_table("approval_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("approval_id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["approval_id", "organization_id"], ["approvals.id", "approvals.organization_id"], ondelete="CASCADE", name="fk_history_approval_tenant"),
        sa.CheckConstraint("status IN ('pending','approved','revision','rejected')", name="ck_history_status"))
    op.create_index("ix_approval_history_approval_id", "approval_history", ["approval_id"])
    op.create_table("notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("object_id", sa.Integer(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id", "organization_id"], ["memberships.user_id", "memberships.organization_id"], ondelete="CASCADE", name="fk_notification_member"),
        sa.CheckConstraint("kind IN ('task','approval')", name="ck_notification_kind"))
    op.create_index("ix_notification_inbox", "notifications", ["organization_id", "user_id", "read_at"])


def downgrade():
    op.drop_table("notifications")
    op.drop_table("approval_history")
    op.drop_table("approvals")
