"""Review cycles and immutable descriptive quality runs."""
from alembic import op
import sqlalchemy as sa
revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('review_cycles',
        sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('task_id', sa.Integer, sa.ForeignKey('tasks.id'), nullable=False), sa.Column('author', sa.String(200), nullable=False),
        sa.Column('comment', sa.Text, nullable=False), sa.Column('context_id', sa.Integer, sa.ForeignKey('context_versions.id')),
        sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False), sa.Column('decided_at', sa.DateTime(timezone=True)),
        sa.Column('idempotency_key', sa.String(100), nullable=False))
    op.create_index('ix_review_cycles_project_id','review_cycles',['project_id'])
    op.create_index('ix_review_cycles_task_id','review_cycles',['task_id'])
    op.create_index('uq_review_open_task','review_cycles',['task_id'], unique=True, sqlite_where=sa.text('decided_at IS NULL'))
    op.create_index('uq_review_submit_key','review_cycles',['project_id','idempotency_key'], unique=True)
    op.create_table('review_decisions',
        sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('cycle_id', sa.Integer, sa.ForeignKey('review_cycles.id'), nullable=False, unique=True),
        sa.Column('outcome', sa.String(20), nullable=False), sa.Column('author', sa.String(200), nullable=False),
        sa.Column('comment', sa.Text, nullable=False), sa.Column('reason', sa.Text, nullable=False),
        sa.Column('context_id', sa.Integer, sa.ForeignKey('context_versions.id')),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False), sa.Column('idempotency_key', sa.String(100), nullable=False))
    op.create_index('ix_review_decisions_project_id','review_decisions',['project_id'])
    op.create_index('uq_review_decision_key','review_decisions',['project_id','idempotency_key'], unique=True)
    op.create_table('quality_runs', sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('period_id', sa.Integer, sa.ForeignKey('analysis_periods.id'), nullable=False),
        sa.Column('calculated_at', sa.DateTime(timezone=True), nullable=False), sa.Column('methodology', sa.String(50), nullable=False),
        sa.Column('snapshot', sa.Text, nullable=False), sa.Column('result', sa.Text, nullable=False))
    op.create_index('ix_quality_runs_project_id','quality_runs',['project_id'])

def downgrade():
    op.drop_table('quality_runs')
    op.drop_table('review_decisions')
    op.drop_table('review_cycles')
