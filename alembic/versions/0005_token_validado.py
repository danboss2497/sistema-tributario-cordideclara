"""RF-USR-04: fecha en la que se verificó la conectividad del token de OpenAI. Solo agrega una columna.

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("usuarios") as t:
        t.add_column(sa.Column("openai_token_validado", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("usuarios") as t:
        t.drop_column("openai_token_validado")
