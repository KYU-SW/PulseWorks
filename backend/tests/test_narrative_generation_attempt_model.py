"""V2-1: NarrativeGenerationAttempt 모델(append-only 생성 시도 기록).

verdict는 native Enum이 아니라 String + CHECK다 - PostgreSQL enum 값
추가/삭제가 downgrade로 되돌릴 수 없는 문제를 피한다. candidate_text
(후보 원문)는 QUARANTINE일 때만 저장할 수 있다 - BLOCK된 환각 수치나
PASS 원문(이미 report.content에 있음)은 이 테이블에 남기지 않는다."""

from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import ClinicalReport, NarrativeGenerationAttempt
from tests.test_clinical_report_model import _draft, _ids


def _report(db_session) -> ClinicalReport:
    patient_id, encounter_id, doctor_id = _ids(db_session)
    report = _draft(patient_id, encounter_id, doctor_id)
    db_session.add(report)
    db_session.commit()
    return report


def _attempt(report: ClinicalReport, **overrides) -> NarrativeGenerationAttempt:
    fields = dict(
        report_id=report.id,
        patient_id=report.patient_id,
        requested_by_user_id=report.created_by_user_id,
        provider="LLM",
        provider_model="test-model",
        provider_version="1",
        verdict="QUARANTINE",
        reason_codes=["banned_phrase_detected"],
        narrative_sha256="a" * 64,
        candidate_text="상태가 악화되었습니다.",
        created_at=datetime.now(timezone.utc),
    )
    fields.update(overrides)
    return NarrativeGenerationAttempt(**fields)


def test_attempt_round_trips_all_columns(db_session):
    report = _report(db_session)
    attempt = _attempt(report)
    db_session.add(attempt)
    db_session.commit()

    fetched = db_session.query(NarrativeGenerationAttempt).filter_by(id=attempt.id).one()
    assert fetched.report_id == report.id
    assert fetched.patient_id == report.patient_id
    assert fetched.requested_by_user_id == report.created_by_user_id
    assert fetched.provider == "LLM"
    assert fetched.provider_model == "test-model"
    assert fetched.provider_version == "1"
    assert fetched.verdict == "QUARANTINE"
    assert fetched.reason_codes == ["banned_phrase_detected"]
    assert fetched.narrative_sha256 == "a" * 64
    assert fetched.candidate_text == "상태가 악화되었습니다."


def test_table_name_is_narrative_generation_attempts():
    assert NarrativeGenerationAttempt.__tablename__ == "narrative_generation_attempts"


def test_unknown_verdict_is_rejected_by_check_constraint(db_session):
    report = _report(db_session)
    db_session.add(_attempt(report, verdict="QUARANTINED", candidate_text=None))
    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("verdict", ["PASS", "BLOCK"])
def test_candidate_text_is_rejected_unless_quarantine(db_session, verdict):
    report = _report(db_session)
    db_session.add(_attempt(report, verdict=verdict, candidate_text="원문"))
    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("verdict", ["PASS", "BLOCK"])
def test_pass_and_block_rows_without_candidate_text_are_allowed(db_session, verdict):
    report = _report(db_session)
    attempt = _attempt(report, verdict=verdict, candidate_text=None)
    db_session.add(attempt)
    db_session.commit()
    assert attempt.id is not None


def test_report_with_attempts_cannot_be_deleted(db_session):
    report = _report(db_session)
    db_session.add(_attempt(report))
    db_session.commit()

    db_session.delete(report)
    with pytest.raises(IntegrityError):
        db_session.commit()
