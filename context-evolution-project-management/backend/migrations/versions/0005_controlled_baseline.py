"""Controlled baseline candidates and append-only decision events."""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('baseline_candidates',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('run_id', sa.Integer, sa.ForeignKey('analysis_runs.id'), nullable=False),
        sa.Column('result_id', sa.Integer, sa.ForeignKey('analysis_results.id'), nullable=False, unique=True),
        sa.Column('context_id', sa.Integer, sa.ForeignKey('context_versions.id'), nullable=False),
        sa.Column('numerator', sa.Integer, nullable=False), sa.Column('denominator', sa.Integer, nullable=False),
        sa.Column('value', sa.Float, nullable=False), sa.Column('evidence', sa.Text, nullable=False),
        sa.Column('formed_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_baseline_candidates_project_id', 'baseline_candidates', ['project_id'])
    op.create_index('ix_baseline_candidates_run_id', 'baseline_candidates', ['run_id'])
    op.create_table('baseline_decisions',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('candidate_id', sa.Integer, sa.ForeignKey('baseline_candidates.id'), nullable=False),
        sa.Column('decision', sa.String(20), nullable=False), sa.Column('author', sa.String(200), nullable=False),
        sa.Column('justification', sa.Text, nullable=False), sa.Column('idempotency_key', sa.String(100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_baseline_decisions_project_id', 'baseline_decisions', ['project_id'])
    op.create_index('uq_baseline_decision_key', 'baseline_decisions', ['project_id', 'idempotency_key'], unique=True)


def downgrade():
    op.drop_table('baseline_decisions')
    op.drop_table('baseline_candidates')
