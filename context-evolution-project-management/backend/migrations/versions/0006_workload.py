"""Append-only workload observations and saved descriptive runs."""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('workload_entries',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('task_id', sa.Integer, sa.ForeignKey('tasks.id')),
        sa.Column('participation_id', sa.Integer, sa.ForeignKey('participations.id')),
        sa.Column('period_id', sa.Integer, sa.ForeignKey('analysis_periods.id')),
        sa.Column('hours', sa.Float, nullable=False),
        sa.Column('author', sa.String(200), nullable=False),
        sa.Column('context_id', sa.Integer, sa.ForeignKey('context_versions.id')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('hours >= 0', name='ck_workload_hours_nonnegative'))
    op.create_index('ix_workload_entries_project_id', 'workload_entries', ['project_id'])
    op.create_table('workload_runs',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('period_id', sa.Integer, sa.ForeignKey('analysis_periods.id'), nullable=False),
        sa.Column('calculated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('methodology', sa.String(50), nullable=False),
        sa.Column('snapshot', sa.Text, nullable=False),
        sa.Column('result', sa.Text, nullable=False))
    op.create_index('ix_workload_runs_project_id', 'workload_runs', ['project_id'])


def downgrade():
    op.drop_table('workload_runs')
    op.drop_table('workload_entries')
