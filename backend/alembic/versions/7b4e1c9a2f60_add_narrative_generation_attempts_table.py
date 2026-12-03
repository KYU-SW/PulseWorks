"""add narrative_generation_attempts table (V2-1)

Revision ID: 7b4e1c9a2f60
Revises: da3029010989
Create Date: 2026-11-30 00:00:00

V2-1 PASS/BLOCK/QUARANTINE 기반. 기존 테이블(clinical_reports 등)과
clinicalreportstatus enum은 전혀 건드리지 않는다 - 새 테이블 하나만
추가한다. verdict는 native Enum이 아니라 String + CHECK라 downgrade에서
DROP TYPE이 필요 없다.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7b4e1c9a2f60'
down_revision: Union[str, None] = 'da3029010989'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('narrative_generation_attempts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('report_id', sa.Integer(), nullable=False),
    sa.Column('patient_id', sa.Integer(), nullable=False),
    sa.Column('requested_by_user_id', sa.Integer(), nullable=False),
    sa.Column('provider', sa.String(), nullable=False),
    sa.Column('provider_model', sa.String(), nullable=False),
    sa.Column('provider_version', sa.String(), nullable=False),
    sa.Column('verdict', sa.String(length=16), nullable=False),
    sa.Column('reason_codes', sa.JSON(), nullable=False),
    sa.Column('narrative_sha256', sa.String(length=64), nullable=False),
    sa.Column('candidate_text', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("verdict IN ('PASS', 'BLOCK', 'QUARANTINE')", name='ck_narrative_attempt_verdict'),
    sa.CheckConstraint("candidate_text IS NULL OR verdict = 'QUARANTINE'", name='ck_narrative_attempt_candidate_text_quarantine_only'),
    sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['report_id'], ['clinical_reports.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['requested_by_user_id'], ['users.id'], ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_narrative_generation_attempts_patient_id'), 'narrative_generation_attempts', ['patient_id'], unique=False)
    op.create_index(op.f('ix_narrative_generation_attempts_report_id'), 'narrative_generation_attempts', ['report_id'], unique=False)
    op.create_index(op.f('ix_narrative_generation_attempts_requested_by_user_id'), 'narrative_generation_attempts', ['requested_by_user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_narrative_generation_attempts_requested_by_user_id'), table_name='narrative_generation_attempts')
    op.drop_index(op.f('ix_narrative_generation_attempts_report_id'), table_name='narrative_generation_attempts')
    op.drop_index(op.f('ix_narrative_generation_attempts_patient_id'), table_name='narrative_generation_attempts')
    op.drop_table('narrative_generation_attempts')
