"""Initial project and task tables."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("projects", sa.Column("id", sa.Integer, primary_key=True), sa.Column("name", sa.String(200), nullable=False), sa.Column("description", sa.Text, nullable=False), sa.Column("stage", sa.String(120), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("tasks", sa.Column("id", sa.Integer, primary_key=True), sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id"), nullable=False), sa.Column("name", sa.String(200), nullable=False), sa.Column("initial_due_date", sa.Date, nullable=False), sa.Column("due_date", sa.Date, nullable=False), sa.Column("status", sa.String(20), nullable=False), sa.Column("completed_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_tasks_project_id", "tasks", ["project_id"])
    op.create_table("task_events", sa.Column("id", sa.Integer, primary_key=True), sa.Column("task_id", sa.Integer, sa.ForeignKey("tasks.id"), nullable=False), sa.Column("field", sa.String(20), nullable=False), sa.Column("old_value", sa.String(100)), sa.Column("new_value", sa.String(100), nullable=False), sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_task_events_task_id", "task_events", ["task_id"])

def downgrade():
    op.drop_table("task_events")
    op.drop_table("tasks")
    op.drop_table("projects")
