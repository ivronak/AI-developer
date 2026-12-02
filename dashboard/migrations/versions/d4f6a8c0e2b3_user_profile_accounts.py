"""Users: designation, notes, Gmail and GitHub login details (passwords stored encrypted)

Revision ID: d4f6a8c0e2b3
Revises: c3e5a7b9d1f2
Create Date: 2026-12-02 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'd4f6a8c0e2b3'
down_revision = 'c3e5a7b9d1f2'
branch_labels = None
depends_on = None

COLS = [('designation', 120), ('gmail_id', 190), ('gmail_pass_enc', None), ('github_id', 120), ('github_pass_enc', None), ('profile_notes', None)]


def upgrade():
    with op.batch_alter_table('users') as b:
        for name, ln in COLS:
            b.add_column(sa.Column(name, sa.String(length=ln) if ln else sa.Text(), nullable=False, server_default=''))


def downgrade():
    with op.batch_alter_table('users') as b:
        for name, _ in COLS:
            b.drop_column(name)
