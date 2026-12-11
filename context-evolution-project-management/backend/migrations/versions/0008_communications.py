"""Work requests, immutable events and descriptive analysis runs."""
from alembic import op
import sqlalchemy as sa
revision='0008'
down_revision='0007'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('work_requests', sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('task_id',sa.Integer,sa.ForeignKey('tasks.id')),
        sa.Column('author_participation_id',sa.Integer,sa.ForeignKey('participations.id'),nullable=False),
        sa.Column('recipient_participation_id',sa.Integer,sa.ForeignKey('participations.id'),nullable=False),
        sa.Column('kind',sa.String(20),nullable=False),sa.Column('subject',sa.String(200),nullable=False),sa.Column('body',sa.Text,nullable=False),
        sa.Column('deadline',sa.DateTime(timezone=True),nullable=False),sa.Column('author',sa.String(200),nullable=False),
        sa.Column('context_id',sa.Integer,sa.ForeignKey('context_versions.id')),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('idempotency_key',sa.String(100),nullable=False))
    op.create_index('ix_work_requests_project_id','work_requests',['project_id'])
    op.create_index('uq_work_request_key','work_requests',['project_id','idempotency_key'],unique=True)
    op.create_table('work_request_events',sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('request_id',sa.Integer,sa.ForeignKey('work_requests.id'),nullable=False),
        sa.Column('kind',sa.String(20),nullable=False),sa.Column('body',sa.Text,nullable=False),sa.Column('author',sa.String(200),nullable=False),
        sa.Column('context_id',sa.Integer,sa.ForeignKey('context_versions.id')),sa.Column('occurred_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('idempotency_key',sa.String(100),nullable=False))
    op.create_index('ix_work_request_events_project_id','work_request_events',['project_id'])
    op.create_index('ix_work_request_events_request_id','work_request_events',['request_id'])
    op.create_index('uq_work_request_event_key','work_request_events',['project_id','idempotency_key'],unique=True)
    op.create_table('communication_runs',sa.Column('id',sa.Integer,primary_key=True),sa.Column('project_id',sa.Integer,sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('period_id',sa.Integer,sa.ForeignKey('analysis_periods.id'),nullable=False),sa.Column('calculated_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('methodology',sa.String(50),nullable=False),sa.Column('snapshot',sa.Text,nullable=False),sa.Column('result',sa.Text,nullable=False))
    op.create_index('ix_communication_runs_project_id','communication_runs',['project_id'])

def downgrade():
    op.drop_table('communication_runs')
    op.drop_table('work_request_events')
    op.drop_table('work_requests')
