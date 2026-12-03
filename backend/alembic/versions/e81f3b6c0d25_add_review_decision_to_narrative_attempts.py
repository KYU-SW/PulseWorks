"""add review decision columns to narrative_generation_attempts (V2-4)

Revision ID: e81f3b6c0d25
Revises: c5a2d8e14b93
Create Date: 2026-11-30 00:00:02

V2-4 AI 검토함 Accept/Reject/Hold. 기존 행은 server_default로 PENDING이
된다. CHECK/FK 추가는 batch_alter_table로 감싼다 - PostgreSQL에서는 일반
ALTER TABLE로, SQLite에서는 테이블 재생성으로 동작한다.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e81f3b6c0d25'
down_revision: Union[str, None] = 'c5a2d8e14b93'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('narrative_generation_attempts') as batch_op:
        batch_op.add_column(sa.Column('review_status', sa.String(length=16), server_default='PENDING', nullable=False))
        batch_op.add_column(sa.Column('reviewed_by_user_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('review_updated_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('review_note', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('hold_reason', sa.Text(), nullable=True))
        batch_op.create_index(batch_op.f('ix_narrative_generation_attempts_reviewed_by_user_id'), ['reviewed_by_user_id'], unique=False)
        batch_op.create_foreign_key('fk_narrative_attempt_reviewed_by_user', 'users', ['reviewed_by_user_id'], ['id'], ondelete='RESTRICT')
        batch_op.create_check_constraint(
            'ck_narrative_attempt_review_status',
            "review_status IN ('PENDING', 'ACCEPTED', 'REJECTED', 'ON_HOLD')",
        )
        batch_op.create_check_constraint(
            'ck_narrative_attempt_review_quarantine_only',
            "review_status = 'PENDING' OR verdict = 'QUARANTINE'",
        )
        batch_op.create_check_constraint(
            'ck_narrative_attempt_review_time_matches_status',
            "(review_status = 'PENDING' AND review_updated_at IS NULL) OR "
            "(review_status <> 'PENDING' AND review_updated_at IS NOT NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table('narrative_generation_attempts') as batch_op:
        batch_op.drop_constraint('ck_narrative_attempt_review_time_matches_status', type_='check')
        batch_op.drop_constraint('ck_narrative_attempt_review_quarantine_only', type_='check')
        batch_op.drop_constraint('ck_narrative_attempt_review_status', type_='check')
        batch_op.drop_constraint('fk_narrative_attempt_reviewed_by_user', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_narrative_generation_attempts_reviewed_by_user_id'))
        batch_op.drop_column('hold_reason')
        batch_op.drop_column('review_note')
        batch_op.drop_column('review_updated_at')
        batch_op.drop_column('reviewed_by_user_id')
        batch_op.drop_column('review_status')
