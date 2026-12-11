"""Independent blockage intervals and descriptive analysis."""
from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone
revision='0009'
down_revision='0008'
branch_labels=None
depends_on=None

def upgrade():
    table=op.create_table('blockage_observation',sa.Column('id',sa.Integer,primary_key=True),sa.Column('started_at',sa.DateTime(timezone=True),nullable=False))
    op.bulk_insert(table,[{'id':1,'started_at':datetime.now(timezone.utc)}])
    op.create_table('blockages',sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('projects.id'),nullable=False),sa.Column('task_id',sa.Integer,sa.ForeignKey('tasks.id'),nullable=False),
        sa.Column('category',sa.String(30),nullable=False),sa.Column('explanation',sa.Text,nullable=False),sa.Column('author',sa.String(200),nullable=False),
        sa.Column('context_id',sa.Integer,sa.ForeignKey('context_versions.id')),sa.Column('started_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('idempotency_key',sa.String(100),nullable=False),sa.Column('ended_at',sa.DateTime(timezone=True)),
        sa.Column('end_author',sa.String(200)),sa.Column('end_comment',sa.Text),sa.Column('end_context_id',sa.Integer,sa.ForeignKey('context_versions.id')),
        sa.Column('end_key',sa.String(100)),sa.Column('end_system',sa.Integer,nullable=False))
    op.create_index('ix_blockages_project_id','blockages',['project_id']);op.create_index('ix_blockages_task_id','blockages',['task_id'])
    op.create_index('uq_active_blockage','blockages',['task_id'],unique=True,sqlite_where=sa.text('ended_at IS NULL'))
    op.create_index('uq_blockage_start_key','blockages',['project_id','idempotency_key'],unique=True)
    op.create_index('uq_blockage_end_key','blockages',['project_id','end_key'],unique=True)
    op.create_table('blockage_runs',sa.Column('id',sa.Integer,primary_key=True),sa.Column('project_id',sa.Integer,sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('period_id',sa.Integer,sa.ForeignKey('analysis_periods.id'),nullable=False),sa.Column('calculated_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('methodology',sa.String(50),nullable=False),sa.Column('snapshot',sa.Text,nullable=False),sa.Column('result',sa.Text,nullable=False))
    op.create_index('ix_blockage_runs_project_id','blockage_runs',['project_id'])

def downgrade():
    op.drop_table('blockage_runs');op.drop_table('blockages');op.drop_table('blockage_observation')
