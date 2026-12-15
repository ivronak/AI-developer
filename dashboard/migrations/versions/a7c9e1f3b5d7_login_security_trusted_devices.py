"""Login security: owner authenticator block flag and 30-day trusted devices

Revision ID: a7c9e1f3b5d7
Revises: f6b8d0c2e4a5
Create Date: 2026-12-09 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'a7c9e1f3b5d7'
down_revision = 'f6b8d0c2e4a5'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as b:
        b.add_column(sa.Column('totp_blocked', sa.Boolean(), nullable=False, server_default='0'))

    op.create_table(
        'trusted_devices',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('device_label', sa.String(length=120), nullable=False),
        sa.Column('ua_hash', sa.String(length=64), nullable=False),
        sa.Column('ip', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('last_used_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_trusted_devices_user_id', 'trusted_devices', ['user_id'])
    op.create_index('ix_trusted_devices_token_hash', 'trusted_devices', ['token_hash'], unique=True)


def downgrade():
    op.drop_index('ix_trusted_devices_token_hash', table_name='trusted_devices')
    op.drop_index('ix_trusted_devices_user_id', table_name='trusted_devices')
    op.drop_table('trusted_devices')
    with op.batch_alter_table('users') as b:
        b.drop_column('totp_blocked')
