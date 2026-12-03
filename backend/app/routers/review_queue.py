"""의사용 AI 검토함(Review Queue).

V2-3: QUARANTINE 판정을 받은 생성 시도(NarrativeGenerationAttempt)를 "왜
격리되었는가"를 파악하는 용도로 보여준다(GET 목록/상세).

V2-4: Accept / Reject / Hold 결정. 가장 중요한 원칙 - 어떤 결정도
ClinicalReport(content/status/reviewed_at/last_modified)나 AiSummary를
바꾸지 않는다. Accept는 "AI 제안을 참고 대상으로 채택한다"는 의사
표시일 뿐이고, 보고서 내용 변경은 기존 의사 편집(PATCH /reports/{id})
경로로만 가능하다. 결정 함수는 attempt의 review_* 필드만 갱신한다.

상태 전이: PENDING -> ACCEPTED | REJECTED | ON_HOLD,
ON_HOLD -> ACCEPTED | REJECTED. ACCEPTED/REJECTED는 최종 상태(409).

접근 범위는 의사용 보고서 목록/상세와 같다: 목록은 PatientAssignment로
담당 환자만, 상세/결정은 can_access_patient를 통과해야 한다. 존재하지
않음, QUARANTINE이 아님(BLOCK/PASS), 미배정 환자는 모두 같은 404다.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import require_roles
from app.models import (
    ClinicalReport,
    NarrativeGenerationAttempt,
    NarrativeReviewStatus,
    NarrativeVerdict,
    Patient,
    PatientAssignment,
    Role,
    User,
)
from app.schemas.clinical_report import ReportContentSnapshot
from app.schemas.review_queue import (
    EvidenceItemOut,
    EvidenceSummaryOut,
    ReviewAcceptRequest,
    ReviewDecisionOut,
    ReviewQueueDetailOut,
    ReviewQueueListItem,
    ReviewQueueListOut,
    ReviewReasonRequest,
)
from app.services.audit import write_audit_log
from app.services.authorization import can_access_patient
from app.services.evidence_grade import assess_evidence

router = APIRouter(prefix="/doctor/review-queue", tags=["review_queue"])

_REVIEW_ITEM_NOT_FOUND_MESSAGE = "검토 항목을 찾을 수 없거나 조회할 수 없습니다."
_DECISION_NOT_ALLOWED_MESSAGE = "이미 검토가 완료된 항목이거나 지금 상태에서 할 수 없는 결정입니다."

_ALLOWED_TRANSITIONS: dict[NarrativeReviewStatus, set[NarrativeReviewStatus]] = {
    NarrativeReviewStatus.PENDING: {
        NarrativeReviewStatus.ACCEPTED,
        NarrativeReviewStatus.REJECTED,
        NarrativeReviewStatus.ON_HOLD,
    },
    NarrativeReviewStatus.ON_HOLD: {
        NarrativeReviewStatus.ACCEPTED,
        NarrativeReviewStatus.REJECTED,
    },
    NarrativeReviewStatus.ACCEPTED: set(),
    NarrativeReviewStatus.REJECTED: set(),
}

_DECISION_AUDIT_ACTIONS = {
    NarrativeReviewStatus.ACCEPTED: "ACCEPT_QUARANTINED_NARRATIVE",
    NarrativeReviewStatus.REJECTED: "REJECT_QUARANTINED_NARRATIVE",
    NarrativeReviewStatus.ON_HOLD: "HOLD_QUARANTINED_NARRATIVE",
}


def _encounter_date(snapshot: ReportContentSnapshot, report: ClinicalReport):
    for encounter in snapshot.emr_snapshot.encounters:
        if encounter.id == report.encounter_id:
            return encounter.start_time.date()
    return None


@router.get("", response_model=ReviewQueueListOut)
def list_review_queue(
    review_status: NarrativeReviewStatus | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.DOCTOR)),
):
    """담당 환자의 QUARANTINE attempt만, 최신순(created_at DESC, id DESC).
    review_status로 거를 수 있다(미지정이면 전체). 원문은 목록에 넣지
    않는다."""
    assigned_patient_ids = db.query(PatientAssignment.patient_id).filter(
        PatientAssignment.staff_user_id == user.id
    )
    query = (
        db.query(NarrativeGenerationAttempt, ClinicalReport, Patient)
        .join(ClinicalReport, ClinicalReport.id == NarrativeGenerationAttempt.report_id)
        .join(Patient, Patient.id == NarrativeGenerationAttempt.patient_id)
        .filter(NarrativeGenerationAttempt.verdict == NarrativeVerdict.QUARANTINE.value)
        .filter(NarrativeGenerationAttempt.patient_id.in_(assigned_patient_ids))
    )
    if review_status is not None:
        query = query.filter(NarrativeGenerationAttempt.review_status == review_status.value)

    total = query.count()
    rows = (
        query.order_by(
            NarrativeGenerationAttempt.created_at.desc(), NarrativeGenerationAttempt.id.desc()
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    items = []
    for attempt, report, patient in rows:
        content = ReportContentSnapshot.model_validate(report.content)
        assessment = assess_evidence(attempt.evidence_claims, content.emr_snapshot)
        items.append(
            ReviewQueueListItem(
                id=attempt.id,
                created_at=attempt.created_at,
                report_id=report.id,
                patient_id=patient.id,
                patient_name=patient.full_name,
                patient_mrn=patient.mrn,
                encounter_id=report.encounter_id,
                encounter_date=_encounter_date(content, report),
                provider=attempt.provider,
                provider_model=attempt.provider_model,
                reason_codes=list(attempt.reason_codes),
                evidence_grade=assessment.grade.value if assessment.grade else None,
                review_status=attempt.review_status,
            )
        )

    return ReviewQueueListOut(items=items, total=total, page=page, page_size=page_size)


def _is_reviewable(attempt: NarrativeGenerationAttempt | None, user: User, db: Session) -> bool:
    return (
        attempt is not None
        and attempt.verdict == NarrativeVerdict.QUARANTINE.value
        and can_access_patient(user, attempt.patient_id, db)
    )


@router.get("/{attempt_id}", response_model=ReviewQueueDetailOut)
def get_review_queue_item(
    attempt_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.DOCTOR)),
):
    attempt = db.query(NarrativeGenerationAttempt).filter_by(id=attempt_id).first()
    if not _is_reviewable(attempt, user, db):
        raise HTTPException(status_code=404, detail=_REVIEW_ITEM_NOT_FOUND_MESSAGE)

    report = db.query(ClinicalReport).filter_by(id=attempt.report_id).one()
    patient = db.query(Patient).filter_by(id=attempt.patient_id).one()
    reviewer = (
        db.query(User).filter_by(id=attempt.reviewed_by_user_id).first()
        if attempt.reviewed_by_user_id is not None
        else None
    )
    content = ReportContentSnapshot.model_validate(report.content)
    assessment = assess_evidence(attempt.evidence_claims, content.emr_snapshot)

    # 격리 원문(PHI)을 의사가 열람한 사실을 남긴다 - reason에는 원문을
    # 넣지 않는다.
    write_audit_log(
        db,
        actor_user_id=user.id,
        action="VIEW_QUARANTINED_NARRATIVE",
        resource_type="NarrativeGenerationAttempt",
        resource_id=str(attempt.id),
        reason="assigned_patient_quarantine_review",
        patient_id=attempt.patient_id,
    )
    db.commit()

    return ReviewQueueDetailOut(
        id=attempt.id,
        created_at=attempt.created_at,
        report_id=report.id,
        patient_id=patient.id,
        patient_name=patient.full_name,
        patient_mrn=patient.mrn,
        encounter_id=report.encounter_id,
        encounter_date=_encounter_date(content, report),
        provider=attempt.provider,
        provider_model=attempt.provider_model,
        provider_version=attempt.provider_version,
        reason_codes=list(attempt.reason_codes),
        candidate_text=attempt.candidate_text,
        evidence=EvidenceSummaryOut(
            grade=assessment.grade.value if assessment.grade else None,
            matched_count=assessment.matched_count,
            total_count=assessment.total_count,
            items=[
                EvidenceItemOut(
                    kind=item.kind, reference=item.reference, label=item.label, matched=item.matched
                )
                for item in assessment.items
            ],
        ),
        review_status=attempt.review_status,
        reviewed_by=attempt.reviewed_by_user_id,
        reviewed_by_name=reviewer.full_name if reviewer else None,
        review_updated_at=attempt.review_updated_at,
        review_note=attempt.review_note,
        hold_reason=attempt.hold_reason,
    )


# --- V2-4 결정 ------------------------------------------------------------


def _attempt_for_update_statement(attempt_id: int):
    return (
        select(NarrativeGenerationAttempt)
        .where(NarrativeGenerationAttempt.id == attempt_id)
        .with_for_update()
    )


def _decide(
    db: Session,
    user: User,
    attempt_id: int,
    new_status: NarrativeReviewStatus,
    text: str | None,
) -> ReviewDecisionOut:
    """attempt 행을 잠그고(SELECT ... FOR UPDATE) 전이를 검증한 뒤
    review_* 필드와 감사 로그를 한 번의 commit으로 남긴다.

    이 함수는 attempt 외의 어떤 테이블도 쓰지 않는다 - ClinicalReport,
    AiSummary는 조회조차 하지 않는다(채택해도 보고서는 그대로)."""
    statement = _attempt_for_update_statement(attempt_id).execution_options(populate_existing=True)
    attempt = db.execute(statement).scalar_one_or_none()
    if not _is_reviewable(attempt, user, db):
        db.rollback()
        raise HTTPException(status_code=404, detail=_REVIEW_ITEM_NOT_FOUND_MESSAGE)

    current = NarrativeReviewStatus(attempt.review_status)
    if new_status not in _ALLOWED_TRANSITIONS[current]:
        db.rollback()
        raise HTTPException(status_code=409, detail=_DECISION_NOT_ALLOWED_MESSAGE)

    now = datetime.now(timezone.utc)
    try:
        attempt.review_status = new_status.value
        attempt.reviewed_by_user_id = user.id
        attempt.review_updated_at = now
        if new_status is NarrativeReviewStatus.ON_HOLD:
            attempt.hold_reason = text
        else:
            attempt.review_note = text

        # 감사 로그에는 상태 전이와 격리 사유 코드만 - 의사 자유 서술과
        # 원문은 넣지 않는다(AuditLog는 append-only라 지울 수 없다).
        write_audit_log(
            db,
            actor_user_id=user.id,
            action=_DECISION_AUDIT_ACTIONS[new_status],
            resource_type="NarrativeGenerationAttempt",
            resource_id=str(attempt.id),
            reason=f"{current.value}->{new_status.value}|{','.join(attempt.reason_codes)}",
            patient_id=attempt.patient_id,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="검토 결정을 저장하는 중 오류가 발생했습니다.")

    return ReviewDecisionOut(
        id=attempt.id,
        review_status=attempt.review_status,
        updated_at=now,
        reviewed_by=user.id,
        reviewed_by_name=user.full_name,
        review_note=attempt.review_note,
        hold_reason=attempt.hold_reason,
    )


@router.post("/{attempt_id}/accept", response_model=ReviewDecisionOut)
def accept_review_item(
    attempt_id: int,
    body: ReviewAcceptRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.DOCTOR)),
):
    """AI 제안을 참고 대상으로 채택한다는 의사 표시. ClinicalReport는
    변경되지 않는다."""
    note = body.note if body is not None else None
    return _decide(db, user, attempt_id, NarrativeReviewStatus.ACCEPTED, note)


@router.post("/{attempt_id}/reject", response_model=ReviewDecisionOut)
def reject_review_item(
    attempt_id: int,
    body: ReviewReasonRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.DOCTOR)),
):
    return _decide(db, user, attempt_id, NarrativeReviewStatus.REJECTED, body.reason)


@router.post("/{attempt_id}/hold", response_model=ReviewDecisionOut)
def hold_review_item(
    attempt_id: int,
    body: ReviewReasonRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.DOCTOR)),
):
    return _decide(db, user, attempt_id, NarrativeReviewStatus.ON_HOLD, body.reason)
