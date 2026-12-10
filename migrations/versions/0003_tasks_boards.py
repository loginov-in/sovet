"""Organization-scoped boards, tasks and assignees."""
from alembic import op
import sqlalchemy as sa

revision = "0003_tasks_boards"
down_revision = "0002_login_attempts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("boards",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.UniqueConstraint("id", "organization_id", name="uq_board_tenant"),
        sa.UniqueConstraint("organization_id", "name", name="uq_board_name"))
    op.create_index("ix_boards_organization_id", "boards", ["organization_id"])
    op.create_table("tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("board_id", sa.Integer()),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("priority", sa.String(20), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("id", "organization_id", name="uq_task_tenant"),
        sa.ForeignKeyConstraint(["board_id", "organization_id"], ["boards.id", "boards.organization_id"], name="fk_task_board_tenant"),
        sa.CheckConstraint("status IN ('todo','doing','done')", name="ck_task_status"),
        sa.CheckConstraint("priority IN ('low','normal','high')", name="ck_task_priority"))
    op.create_index("ix_tasks_organization_id", "tasks", ["organization_id"])
    op.create_table("task_assignees",
        sa.Column("task_id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["task_id", "organization_id"], ["tasks.id", "tasks.organization_id"], ondelete="CASCADE", name="fk_assignee_task_tenant"),
        sa.ForeignKeyConstraint(["user_id", "organization_id"], ["memberships.user_id", "memberships.organization_id"], ondelete="CASCADE", name="fk_assignee_member_tenant"))


def downgrade():
    op.drop_table("task_assignees")
    op.drop_table("tasks")
    op.drop_table("boards")
