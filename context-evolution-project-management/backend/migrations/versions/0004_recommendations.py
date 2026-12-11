"""Recommendations, append-only decisions and action outcomes."""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('recommendations', sa.Column('id', sa.Integer, primary_key=True), sa.Column('project_id', sa.Integer, sa.ForeignKey('projects.id'), nullable=False), sa.Column('result_id', sa.Integer, sa.ForeignKey('analysis_results.id'), nullable=False), sa.Column('rule_code', sa.String(80), nullable=False), sa.Column('rule_version', sa.String(20), nullable=False), sa.Column('title', sa.Text, nullable=False), sa.Column('explanation', sa.Text, nullable=False), sa.Column('steps', sa.Text, nullable=False), sa.Column('evidence', sa.Text, nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_recommendations_project_id', 'recommendations', ['project_id'])
    op.create_index('ix_recommendations_result_id', 'recommendations', ['result_id'])
    op.create_index('uq_recommendation_rule', 'recommendations', ['result_id', 'rule_code', 'rule_version'], unique=True)
    op.create_table('recommendation_decisions', sa.Column('id', sa.Integer, primary_key=True), sa.Column('recommendation_id', sa.Integer, sa.ForeignKey('recommendations.id'), nullable=False), sa.Column('decision', sa.String(20), nullable=False), sa.Column('author', sa.String(200), nullable=False), sa.Column('comment', sa.Text, nullable=False), sa.Column('idempotency_key', sa.String(100), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_recommendation_decisions_recommendation_id', 'recommendation_decisions', ['recommendation_id'])
    op.create_index('uq_decision_key', 'recommendation_decisions', ['recommendation_id', 'idempotency_key'], unique=True)
    op.create_table('action_outcomes', sa.Column('id', sa.Integer, primary_key=True), sa.Column('decision_id', sa.Integer, sa.ForeignKey('recommendation_decisions.id'), nullable=False), sa.Column('status', sa.String(20), nullable=False), sa.Column('description', sa.Text, nullable=False), sa.Column('author', sa.String(200), nullable=False), sa.Column('idempotency_key', sa.String(100), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_action_outcomes_decision_id', 'action_outcomes', ['decision_id'])
    op.create_index('uq_outcome_key', 'action_outcomes', ['decision_id', 'idempotency_key'], unique=True)


def downgrade():
    op.drop_table('action_outcomes')
    op.drop_table('recommendation_decisions')
    op.drop_table('recommendations')
