"""Project logo: the file kept on the dashboard, where it came from (auto from the live site / uploaded), when it was last looked for

Revision ID: e5a7c9b1d3f4
Revises: d4f6a8c0e2b3
Create Date: 2026-12-03 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'e5a7c9b1d3f4'
down_revision = 'd4f6a8c0e2b3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('projects') as b:
        b.add_column(sa.Column('logo_file', sa.String(length=120), nullable=False, server_default=''))
        b.add_column(sa.Column('logo_source', sa.String(length=10), nullable=False, server_default=''))
        b.add_column(sa.Column('logo_checked_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('projects') as b:
        b.drop_column('logo_checked_at')
        b.drop_column('logo_source')
        b.drop_column('logo_file')
