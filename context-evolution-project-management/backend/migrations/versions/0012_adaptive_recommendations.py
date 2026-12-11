"""Recommendations from immutable multidimensional results."""
from alembic import op
import sqlalchemy as sa
revision='0012'
down_revision='0011'
branch_labels=depends_on=None

def upgrade():
    op.create_table('adaptive_recommendations',sa.Column('id',sa.Integer,primary_key=True),sa.Column('project_id',sa.Integer,sa.ForeignKey('projects.id'),nullable=False),sa.Column('result_id',sa.Integer,sa.ForeignKey('adaptive_results.id'),nullable=False),sa.Column('rule_version',sa.String(30),nullable=False),sa.Column('title',sa.Text,nullable=False),sa.Column('explanation',sa.Text,nullable=False),sa.Column('steps',sa.Text,nullable=False),sa.Column('evidence',sa.Text,nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_adaptive_recommendations_project_id','adaptive_recommendations',['project_id'])
    op.create_index('uq_adaptive_recommendation_rule','adaptive_recommendations',['result_id','rule_version'],unique=True)
    op.create_table('adaptive_recommendation_decisions',sa.Column('id',sa.Integer,primary_key=True),sa.Column('recommendation_id',sa.Integer,sa.ForeignKey('adaptive_recommendations.id'),nullable=False),sa.Column('decision',sa.String(20),nullable=False),sa.Column('author',sa.String(200),nullable=False),sa.Column('comment',sa.Text,nullable=False),sa.Column('idempotency_key',sa.String(100),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_adaptive_recommendation_decisions_recommendation_id','adaptive_recommendation_decisions',['recommendation_id'])
    op.create_index('uq_adaptive_rec_decision_key','adaptive_recommendation_decisions',['recommendation_id','idempotency_key'],unique=True)
    op.create_table('adaptive_action_outcomes',sa.Column('id',sa.Integer,primary_key=True),sa.Column('decision_id',sa.Integer,sa.ForeignKey('adaptive_recommendation_decisions.id'),nullable=False),sa.Column('status',sa.String(20),nullable=False),sa.Column('description',sa.Text,nullable=False),sa.Column('author',sa.String(200),nullable=False),sa.Column('idempotency_key',sa.String(100),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_adaptive_action_outcomes_decision_id','adaptive_action_outcomes',['decision_id'])
    op.create_index('uq_adaptive_outcome_key','adaptive_action_outcomes',['decision_id','idempotency_key'],unique=True)

def downgrade():
    for table in ('adaptive_action_outcomes','adaptive_recommendation_decisions','adaptive_recommendations'): op.drop_table(table)
