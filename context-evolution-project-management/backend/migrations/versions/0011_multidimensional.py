"""Saved multidimensional runs and component decisions."""
from datetime import datetime, timezone
from alembic import op
import sqlalchemy as sa
revision = '0011'
down_revision = '0010'
branch_labels = depends_on = None

def upgrade():
    coverage = op.create_table('adaptive_coverage', sa.Column('component', sa.String(1), primary_key=True), sa.Column('started_at', sa.DateTime(timezone=True), nullable=False))
    op.bulk_insert(coverage, [{'component': k, 'started_at': datetime.now(timezone.utc)} for k in ('Q','C')])
    op.create_table('adaptive_runs', sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False), sa.Column('algorithm', sa.String(60), nullable=False), sa.Column('input_hash', sa.String(64), nullable=False), sa.Column('calculated_at', sa.DateTime(timezone=True), nullable=False), sa.Column('snapshot', sa.Text, nullable=False))
    op.create_index('ix_adaptive_runs_project_id','adaptive_runs',['project_id'])
    op.create_index('uq_adaptive_run_hash','adaptive_runs',['project_id','input_hash'],unique=True)
    op.create_table('adaptive_results', sa.Column('id', sa.Integer, primary_key=True), sa.Column('run_id', sa.Integer, sa.ForeignKey('adaptive_runs.id'), nullable=False), sa.Column('period_id', sa.Integer, sa.ForeignKey('analysis_periods.id'), nullable=False), sa.Column('component', sa.String(1), nullable=False), sa.Column('result', sa.Text, nullable=False))
    op.create_index('ix_adaptive_results_run_id','adaptive_results',['run_id'])
    op.create_index('uq_adaptive_result','adaptive_results',['run_id','period_id','component'],unique=True)
    op.create_table('adaptive_candidates', sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False), sa.Column('run_id', sa.Integer, sa.ForeignKey('adaptive_runs.id'), nullable=False), sa.Column('result_id', sa.Integer, sa.ForeignKey('adaptive_results.id'), nullable=False), sa.Column('component', sa.String(1), nullable=False), sa.Column('context_id', sa.Integer, sa.ForeignKey('context_versions.id'), nullable=False), sa.Column('evidence', sa.Text, nullable=False), sa.Column('formed_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_adaptive_candidates_project_id','adaptive_candidates',['project_id'])
    op.create_table('adaptive_decisions', sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False), sa.Column('candidate_id', sa.Integer, sa.ForeignKey('adaptive_candidates.id'), nullable=False), sa.Column('decision', sa.String(10), nullable=False), sa.Column('author', sa.String(200), nullable=False), sa.Column('justification', sa.Text, nullable=False), sa.Column('idempotency_key', sa.String(100), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_adaptive_decisions_project_id','adaptive_decisions',['project_id'])
    op.create_index('uq_adaptive_decision_key','adaptive_decisions',['project_id','idempotency_key'],unique=True)
    op.create_index('uq_adaptive_candidate_decision','adaptive_decisions',['candidate_id'],unique=True)

def downgrade():
    for name in ('adaptive_decisions','adaptive_candidates','adaptive_results','adaptive_runs','adaptive_coverage'):
        op.drop_table(name)
