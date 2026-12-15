"""Trusted devices: custom device name, mobile/computer type, and IP location

Revision ID: b8d0f2a4c6e8
Revises: a7c9e1f3b5d7
Create Date: 2026-12-09 10:25:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'b8d0f2a4c6e8'
down_revision = 'a7c9e1f3b5d7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('trusted_devices') as b:
        b.add_column(sa.Column('device_name', sa.String(length=120), nullable=False, server_default=''))
        b.add_column(sa.Column('device_type', sa.String(length=20), nullable=False, server_default='computer'))
        b.add_column(sa.Column('location', sa.String(length=120), nullable=False, server_default=''))


def downgrade():
    with op.batch_alter_table('trusted_devices') as b:
        b.drop_column('location')
        b.drop_column('device_type')
        b.drop_column('device_name')
