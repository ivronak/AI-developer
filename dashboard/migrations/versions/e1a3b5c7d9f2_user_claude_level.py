"""Users: Claude level (root / darja1), recorded only; the owner is Root, everybody else defaults to Darja 1

Revision ID: e1a3b5c7d9f2
Revises: d0f2a4c6e8b1
"""
from alembic import op
import sqlalchemy as sa

revision = "e1a3b5c7d9f2"
down_revision = "d0f2a4c6e8b1"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("claude_level", sa.String(length=10), nullable=False, server_default="darja1"))
    op.execute("UPDATE users SET claude_level = 'root' WHERE role = 'owner'")


def downgrade():
    with op.batch_alter_table("users") as b:
        b.drop_column("claude_level")
