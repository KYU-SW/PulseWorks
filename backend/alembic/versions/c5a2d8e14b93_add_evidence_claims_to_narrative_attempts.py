"""add evidence_claims to narrative_generation_attempts (V2-3)

Revision ID: c5a2d8e14b93
Revises: 7b4e1c9a2f60
Create Date: 2026-11-30 00:00:01

V2-3 AI 검토함의 Evidence Match Grade 계산 입력. nullable 컬럼 하나만
추가한다 - 기존 행은 NULL(등급 판정 불가)로 남는다.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c5a2d8e14b93'
down_revision: Union[str, None] = '7b4e1c9a2f60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('narrative_generation_attempts', sa.Column('evidence_claims', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('narrative_generation_attempts', 'evidence_claims')
