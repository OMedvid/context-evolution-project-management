"""Team, assignments and immutable context versions."""
from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("projects", sa.Column("conditions", sa.Text(), nullable=False, server_default=""))
    op.create_table("members", sa.Column("id", sa.Integer, primary_key=True), sa.Column("name", sa.String(200), nullable=False), sa.Column("specialization", sa.String(200)))
    op.create_table("participations", sa.Column("id", sa.Integer, primary_key=True), sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id"), nullable=False), sa.Column("member_id", sa.Integer, sa.ForeignKey("members.id"), nullable=False), sa.Column("role", sa.String(20), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True), nullable=False), sa.Column("ended_at", sa.DateTime(timezone=True)))
    op.create_index("ix_participations_project_id", "participations", ["project_id"])
    op.create_index("uq_active_participation", "participations", ["project_id", "member_id"], unique=True, sqlite_where=sa.text("ended_at IS NULL"))
    op.create_table("context_versions", sa.Column("id", sa.Integer, primary_key=True), sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id"), nullable=False), sa.Column("version", sa.Integer, nullable=False), sa.Column("previous_id", sa.Integer, sa.ForeignKey("context_versions.id")), sa.Column("stage", sa.String(120), nullable=False), sa.Column("conditions", sa.Text, nullable=False), sa.Column("reason", sa.Text, nullable=False), sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False), sa.Column("team_snapshot", sa.Text, nullable=False))
    op.create_index("ix_context_versions_project_id", "context_versions", ["project_id"])
    op.create_index("uq_context_project_version", "context_versions", ["project_id", "version"], unique=True)
    op.create_table("assignments", sa.Column("id", sa.Integer, primary_key=True), sa.Column("task_id", sa.Integer, sa.ForeignKey("tasks.id"), nullable=False), sa.Column("participation_id", sa.Integer, sa.ForeignKey("participations.id"), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True), nullable=False), sa.Column("ended_at", sa.DateTime(timezone=True)))
    op.create_index("ix_assignments_task_id", "assignments", ["task_id"])
    with op.batch_alter_table("task_events") as batch:
        batch.add_column(sa.Column("context_version_id", sa.Integer, nullable=True))
        batch.create_foreign_key("fk_event_context", "context_versions", ["context_version_id"], ["id"])
    conn = op.get_bind()
    projects = conn.execute(sa.text("SELECT id, stage FROM projects")).fetchall()
    for project in projects:
        conn.execute(sa.text("INSERT INTO context_versions (project_id, version, previous_id, stage, conditions, reason, effective_at, team_snapshot) VALUES (:id, 1, NULL, :stage, '', :reason, :time, '[]')"), {"id": project.id, "stage": project.stage, "reason": "Початкове збереження контексту під час оновлення системи", "time": datetime.now(timezone.utc)})

def downgrade():
    with op.batch_alter_table("task_events") as batch:
        batch.drop_constraint("fk_event_context", type_="foreignkey")
        batch.drop_column("context_version_id")
    op.drop_table("assignments")
    op.drop_table("context_versions")
    op.drop_table("participations")
    op.drop_table("members")
    op.drop_column("projects", "conditions")
