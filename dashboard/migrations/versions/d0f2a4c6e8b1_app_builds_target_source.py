"""App test builds: which backend the test app talks to (beta preview or live) and which branch it was built from

Revision ID: d0f2a4c6e8b1
Revises: c9e1f3a5b7d9
"""
from alembic import op
import sqlalchemy as sa

revision = "d0f2a4c6e8b1"
down_revision = "c9e1f3a5b7d9"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("app_builds") as b:
        b.add_column(sa.Column("target", sa.String(length=10), nullable=False, server_default="beta"))
        b.add_column(sa.Column("source", sa.String(length=160), nullable=False, server_default=""))


def downgrade():
    with op.batch_alter_table("app_builds") as b:
        b.drop_column("source")
        b.drop_column("target")
