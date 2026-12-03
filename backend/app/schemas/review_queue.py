"""V2-3: 의사용 읽기 전용 AI 검토함 응답 스키마.

환자용 스키마(app/schemas/patient_report.py)와 완전히 분리된 클래스다 -
candidate_text는 이 의사 전용 스키마의 상세 응답에만 존재한다."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

_MAX_DECISION_TEXT = 2000


def _blank_to_none(value: str | None) -> str | None:
    if value is None or value.strip() == "":
        return None
    return value.strip()


class ReviewQueueListItem(BaseModel):
    """목록용 - 원문(candidate_text)은 포함하지 않는다(상세에서만)."""

    id: int
    created_at: datetime
    report_id: int
    patient_id: int
    patient_name: str
    patient_mrn: str
    encounter_id: int | None
    encounter_date: date | None
    provider: str
    provider_model: str
    reason_codes: list[str]
    # FULL_MATCH | PARTIAL_MATCH | NO_MATCH, 근거 기록이 없으면 None(판정 불가)
    evidence_grade: str | None
    # V2-4: PENDING | ACCEPTED | REJECTED | ON_HOLD
    review_status: str


class ReviewQueueListOut(BaseModel):
    items: list[ReviewQueueListItem]
    total: int
    page: int
    page_size: int


class EvidenceItemOut(BaseModel):
    kind: str
    reference: str
    label: str
    matched: bool


class EvidenceSummaryOut(BaseModel):
    grade: str | None
    matched_count: int
    total_count: int
    items: list[EvidenceItemOut]


class ReviewQueueDetailOut(BaseModel):
    id: int
    created_at: datetime
    report_id: int
    patient_id: int
    patient_name: str
    patient_mrn: str
    encounter_id: int | None
    encounter_date: date | None
    provider: str
    provider_model: str
    provider_version: str
    reason_codes: list[str]
    candidate_text: str | None
    evidence: EvidenceSummaryOut
    # V2-4 검토 결정
    review_status: str
    reviewed_by: int | None
    reviewed_by_name: str | None
    review_updated_at: datetime | None
    review_note: str | None
    hold_reason: str | None


# --- V2-4 결정 요청/응답 --------------------------------------------------


class ReviewAcceptRequest(BaseModel):
    """채택 - 의사 표시일 뿐이다. 보고서 내용(narrative 등)을 받는 필드는
    없다(extra="forbid"가 그런 시도를 422로 거부한다)."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=_MAX_DECISION_TEXT)

    @field_validator("note")
    @classmethod
    def _normalize(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class ReviewReasonRequest(BaseModel):
    """기각/보류 - 사유 필수(공백만이면 422)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=_MAX_DECISION_TEXT)

    @field_validator("reason")
    @classmethod
    def _require_text(cls, value: str) -> str:
        normalized = _blank_to_none(value)
        if normalized is None:
            raise ValueError("사유를 입력해야 합니다.")
        return normalized


class ReviewDecisionOut(BaseModel):
    id: int
    review_status: str
    updated_at: datetime
    reviewed_by: int
    # 결정 직후 화면이 상세를 다시 조회하지 않고 "결정한 의사"를 보여주기 위함.
    reviewed_by_name: str
    review_note: str | None
    hold_reason: str | None
