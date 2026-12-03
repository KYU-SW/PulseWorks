from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, JSON, String, Text

from app.core.db import Base


class NarrativeGenerationAttempt(Base):
    """V2-1: generate-narrative 호출 1건의 provider 결과와 검증 판정
    (PASS/BLOCK/QUARANTINE). 생성 결과 필드(verdict/reason_codes/
    candidate_text/narrative_sha256/evidence_claims/provider*)는 기록 후
    절대 바뀌지 않고 행도 삭제하지 않는다. V2-4부터 review_* 필드(의사의
    검토 결정)만 AI 검토함 결정 API가 갱신한다 - 전이 이력은 AuditLog에
    남는다.

    NARRATIVE_QUARANTINE_ENABLED=true일 때만 기록된다 - flag가 꺼져 있으면
    V1과 완전히 같게 동작해야 하므로 아무 행도 쓰지 않는다.

    후보 원문(candidate_text)은 QUARANTINE일 때만 저장한다. 이 원문은
    ClinicalReport.content에 절대 들어가지 않는다 - 환자 API는 content만
    읽으므로 격리된 원문이 환자에게 노출될 경로가 구조적으로 없다.
    BLOCK된 원문(예: 스냅샷에 없는 환각 수치)은 보존 가치가 없어 해시와
    사유 코드만 남기고, PASS 원문은 이미 report.content에 있다.
    """

    __tablename__ = "narrative_generation_attempts"
    __table_args__ = (
        # native Enum이 아니라 CHECK다 - PostgreSQL enum 값 추가는
        # downgrade로 되돌릴 수 없고 Alembic autogenerate가 감지하지 못한다.
        CheckConstraint(
            "verdict IN ('PASS', 'BLOCK', 'QUARANTINE')",
            name="ck_narrative_attempt_verdict",
        ),
        CheckConstraint(
            "candidate_text IS NULL OR verdict = 'QUARANTINE'",
            name="ck_narrative_attempt_candidate_text_quarantine_only",
        ),
        # V2-4: 검토 결정. QUARANTINE만 결정 대상이고, 결정된 상태는 반드시
        # 결정 시각을 가지며 PENDING은 결정 시각이 없다.
        CheckConstraint(
            "review_status IN ('PENDING', 'ACCEPTED', 'REJECTED', 'ON_HOLD')",
            name="ck_narrative_attempt_review_status",
        ),
        CheckConstraint(
            "review_status = 'PENDING' OR verdict = 'QUARANTINE'",
            name="ck_narrative_attempt_review_quarantine_only",
        ),
        CheckConstraint(
            "(review_status = 'PENDING' AND review_updated_at IS NULL) OR "
            "(review_status <> 'PENDING' AND review_updated_at IS NOT NULL)",
            name="ck_narrative_attempt_review_time_matches_status",
        ),
    )

    id = Column(Integer, primary_key=True)
    report_id = Column(
        Integer,
        ForeignKey("clinical_reports.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    patient_id = Column(
        Integer,
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    requested_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # NarrativeProviderResult.provider/model/version - 항상 서버가 채운
    # 값이다(LLM 자기 보고 값이 아님).
    provider = Column(String, nullable=False)
    provider_model = Column(String, nullable=False)
    provider_version = Column(String, nullable=False)
    verdict = Column(String(16), nullable=False)
    # 검증 사유 코드 목록(list[str], 검사 순서). PASS는 [].
    reason_codes = Column(JSON, nullable=False)
    # provider가 만든 narrative 원문의 SHA-256(hex). 원문을 저장하지 않는
    # BLOCK/PASS도 "어떤 텍스트였는지"를 나중에 대조할 수 있게 한다.
    narrative_sha256 = Column(String(64), nullable=False)
    candidate_text = Column(Text, nullable=True)
    # V2-3: provider가 스스로 밝힌 근거(cited_record_ids/mentioned_measurements/
    # mentioned_vital_signs)를 그대로 남긴다 - AI 검토함의 Evidence Match
    # Grade 계산 입력이다(app/services/evidence_grade.py). V2-3 이전에
    # 기록된 행은 NULL이며 등급을 매기지 않는다(판정 불가).
    evidence_claims = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)

    # V2-4: 의사의 검토 결정(NarrativeReviewStatus). ACCEPTED도 보고서를
    # 바꾸지 않는다 - 보고서 내용 변경은 기존 PATCH /reports/{id}로만.
    review_status = Column(String(16), nullable=False, default="PENDING", server_default="PENDING")
    reviewed_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    review_updated_at = Column(DateTime(timezone=True), nullable=True)
    # ACCEPTED의 메모(선택) 또는 REJECTED의 기각 사유. 의사 자유 서술이라
    # AuditLog에는 넣지 않는다.
    review_note = Column(Text, nullable=True)
    # ON_HOLD 사유 - 이후 ACCEPTED/REJECTED로 가도 지우지 않는다.
    hold_reason = Column(Text, nullable=True)
