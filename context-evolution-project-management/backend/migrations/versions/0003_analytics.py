"""Analysis periods, runs and immutable results."""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('analysis_periods', sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False), sa.Column('name', sa.String(200), nullable=False), sa.Column('start_date', sa.Date, nullable=False), sa.Column('end_date', sa.Date, nullable=False), sa.Column('closed_at', sa.DateTime(timezone=True)))
    op.create_index('ix_analysis_periods_project_id', 'analysis_periods', ['project_id'])
    op.create_table('analysis_runs', sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False), sa.Column('input_hash', sa.String(64), nullable=False), sa.Column('algorithm', sa.String(40), nullable=False), sa.Column('parameters', sa.Text, nullable=False), sa.Column('input_snapshot', sa.Text, nullable=False), sa.Column('calculated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_analysis_runs_project_id', 'analysis_runs', ['project_id'])
    op.create_index('uq_analysis_input', 'analysis_runs', ['project_id', 'input_hash'], unique=True)
    op.create_table('analysis_results', sa.Column('id', sa.Integer, primary_key=True), sa.Column('run_id', sa.Integer, sa.ForeignKey('analysis_runs.id'), nullable=False), sa.Column('period_id', sa.Integer, sa.ForeignKey('analysis_periods.id'), nullable=False), sa.Column('previous_id', sa.Integer, sa.ForeignKey('analysis_results.id')), sa.Column('result_json', sa.Text, nullable=False))
    op.create_index('ix_analysis_results_run_id', 'analysis_results', ['run_id'])


def downgrade():
    op.drop_table('analysis_results')
    op.drop_table('analysis_runs')
    op.drop_table('analysis_periods')
