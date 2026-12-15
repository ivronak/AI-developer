"""Server paused flag for pausing deploys/commands per server

Revision ID: f6b8d0c2e4a5
Revises: e5a7c9b1d3f4
Create Date: 2026-12-04 16:56:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'f6b8d0c2e4a5'
down_revision = 'e5a7c9b1d3f4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('servers') as b:
        b.add_column(sa.Column('paused', sa.Boolean(), nullable=False, server_default='0'))


def downgrade():
    with op.batch_alter_table('servers') as b:
        b.drop_column('paused')
