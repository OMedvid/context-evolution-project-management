"""Immutable team profile runs."""
from alembic import op
import sqlalchemy as sa
revision='0010'
down_revision='0009'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('team_profile_runs',sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('period_id',sa.Integer,sa.ForeignKey('analysis_periods.id'),nullable=False),
        sa.Column('calculated_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('methodology',sa.String(50),nullable=False),sa.Column('snapshot',sa.Text,nullable=False),sa.Column('result',sa.Text,nullable=False))
    op.create_index('ix_team_profile_runs_project_id','team_profile_runs',['project_id'])

def downgrade(): op.drop_table('team_profile_runs')
