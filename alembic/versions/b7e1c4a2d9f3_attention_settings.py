"""attention settings for the attendance page

Revision ID: b7e1c4a2d9f3
Revises: 9d4bb6112e58
Create Date: 2026-12-12 00:10:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7e1c4a2d9f3'
down_revision: Union[str, Sequence[str], None] = '9d4bb6112e58'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('organisations', sa.Column('attention_rate', sa.Integer(), server_default='75', nullable=False))
    op.add_column('organisations', sa.Column('attention_missed', sa.Integer(), server_default='3', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('organisations', 'attention_missed')
    op.drop_column('organisations', 'attention_rate')
