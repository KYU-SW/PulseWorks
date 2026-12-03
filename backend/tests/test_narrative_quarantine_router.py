"""V2-1: POST /reports/{id}/generate-narrative의 PASS/BLOCK/QUARANTINE 배선.

flag=false(기본값)이면 V1과 완전히 같아야 한다 - 응답, report.content,
AiSummary, AuditLog 어느 것도 달라지지 않고 NarrativeGenerationAttempt도
쓰지 않는다.

flag=true여도 V2-1은 기반만 만든다 - QUARANTINE도 HTTP 응답은 V1의
검증 실패(502 + 일반 메시지)와 같고, report.content에는 절대 들어가지
않는다. 차이는 생성 시도 기록과 감사 로그가 남는다는 것뿐이다."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.models import AiSummary, AuditLog, ClinicalReport, NarrativeGenerationAttempt
from app.services.narrative_providers.base import MentionedMeasurement, NarrativeProviderResult
from scripts.seed_synthetic_data import seed
from tests.test_generate_narrative_provider_router import (
    ENDOCRINE_DOCTOR_EMAIL,
    VALID_LLM_RESULT,
    _FakeProvider,
    _create_report,
    _endo_patient,
    _first_encounter_id,
    _generate,
    _login,
)

client = TestClient(app)

VALIDATION_FAILED_MESSAGE = "생성된 설명문이 검증을 통과하지 못했습니다."

# 근거(HbA1c 7.2%)는 실제 스냅샷과 일치하고, 금지 문구 하나만 문제다.
QUARANTINE_NARRATIVE = "HbA1c 7.2%로 상태가 악화되었습니다."
QUARANTINE_LLM_RESULT = NarrativeProviderResult(
    narrative=QUARANTINE_NARRATIVE,
    cited_record_ids=[],
    mentioned_measurements=[MentionedMeasurement("HbA1c", 7.2, "%")],
    provider="LLM",
    model="test-model",
    version="1",
)

# 스냅샷에 없는 수치(환각) - flag와 무관하게 항상 BLOCK이다.
BLOCK_NARRATIVE = "HbA1c 9.9%입니다."
BLOCK_LLM_RESULT = NarrativeProviderResult(
    narrative=BLOCK_NARRATIVE,
    cited_record_ids=[],
    mentioned_measurements=[MentionedMeasurement("HbA1c", 9.9, "%")],
    provider="LLM",
    model="test-model",
    version="1",
)


@pytest.fixture(autouse=True)
def _default_to_mock_settings(monkeypatch):
    monkeypatch.setattr(
        "app.services.narrative_providers.factory.get_settings",
        lambda: Settings(_env_file=None, narrative_provider="mock"),
    )


def _set_quarantine_flag(monkeypatch, enabled: bool) -> None:
    monkeypatch.setattr(
        "app.routers.clinical_reports.get_settings",
        lambda: Settings(_env_file=None, narrative_quarantine_enabled=enabled),
    )


def _use_provider(monkeypatch, result: NarrativeProviderResult) -> None:
    provider = _FakeProvider(result=result)
    monkeypatch.setattr("app.routers.clinical_reports.get_narrative_provider", lambda: provider)


def _setup(db_session) -> tuple[str, dict]:
    seed(db_session)
    patient = _endo_patient(db_session)
    token = _login(ENDOCRINE_DOCTOR_EMAIL)
    created = _create_report(token, patient.id, _first_encounter_id(db_session, patient.id))
    return token, created


def _counts(db_session) -> tuple[int, int, int]:
    return (
        db_session.query(AiSummary).count(),
        db_session.query(AuditLog).count(),
        db_session.query(NarrativeGenerationAttempt).count(),
    )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ============================== flag=false: V1과 동일 ===========================


@pytest.mark.parametrize("result", [QUARANTINE_LLM_RESULT, BLOCK_LLM_RESULT], ids=["quarantine", "block"])
def test_flag_off_rejected_result_behaves_exactly_like_v1(db_session, override_get_db, monkeypatch, result):
    _set_quarantine_flag(monkeypatch, False)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, result)
    before = _counts(db_session)

    response = _generate(created["id"], token)

    assert response.status_code == 502
    assert response.json() == {"detail": VALIDATION_FAILED_MESSAGE}
    assert _counts(db_session) == before
    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    assert report.content["narrative"] is None


def test_flag_off_pass_writes_no_attempt_row(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, False)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, VALID_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 200
    assert response.json()["content"]["narrative"] == VALID_LLM_RESULT.narrative
    assert db_session.query(NarrativeGenerationAttempt).count() == 0


def test_flag_defaults_to_off_when_not_configured(db_session, override_get_db, monkeypatch):
    monkeypatch.delenv("NARRATIVE_QUARANTINE_ENABLED", raising=False)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 502
    assert db_session.query(NarrativeGenerationAttempt).count() == 0


# ============================== flag=true: QUARANTINE ===========================


def test_flag_on_quarantine_keeps_v1_response_and_never_touches_content(
    db_session, override_get_db, monkeypatch
):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)
    ai_summary_before = db_session.query(AiSummary).count()

    response = _generate(created["id"], token)

    assert response.status_code == 502
    assert response.json() == {"detail": VALIDATION_FAILED_MESSAGE}
    assert QUARANTINE_NARRATIVE not in response.text
    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    assert report.content == created["content"]
    assert report.content["narrative"] is None
    assert report.status.value == "DRAFT"
    assert db_session.query(AiSummary).count() == ai_summary_before


def test_flag_on_quarantine_records_attempt_with_candidate_text(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)

    _generate(created["id"], token)

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.report_id == created["id"]
    assert attempt.patient_id == created["patient_id"]
    assert attempt.verdict == "QUARANTINE"
    assert attempt.reason_codes == ["banned_phrase_detected"]
    assert attempt.candidate_text == QUARANTINE_NARRATIVE
    assert attempt.narrative_sha256 == _sha256(QUARANTINE_NARRATIVE)
    assert (attempt.provider, attempt.provider_model, attempt.provider_version) == ("LLM", "test-model", "1")


def test_flag_on_quarantine_writes_narrative_quarantined_audit_without_text(
    db_session, override_get_db, monkeypatch
):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)

    _generate(created["id"], token)

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    audit = db_session.query(AuditLog).filter_by(action="NARRATIVE_QUARANTINED").one()
    assert audit.resource_type == "NarrativeGenerationAttempt"
    assert audit.resource_id == str(attempt.id)
    assert audit.patient_id == created["patient_id"]
    assert audit.reason == "banned_phrase_detected"
    assert QUARANTINE_NARRATIVE not in audit.reason
    assert db_session.query(AuditLog).filter_by(action="GENERATE_REPORT_NARRATIVE").count() == 0


def test_flag_on_quarantined_report_can_still_be_regenerated(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)
    _generate(created["id"], token)

    _use_provider(monkeypatch, VALID_LLM_RESULT)
    response = _generate(created["id"], token)

    assert response.status_code == 200
    assert response.json()["content"]["narrative"] == VALID_LLM_RESULT.narrative


# ============================== flag=true: BLOCK ================================


def test_flag_on_block_records_attempt_without_candidate_text(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, BLOCK_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 502
    assert response.json() == {"detail": VALIDATION_FAILED_MESSAGE}
    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.verdict == "BLOCK"
    assert attempt.reason_codes == ["measurement_not_in_snapshot"]
    assert attempt.candidate_text is None
    assert attempt.narrative_sha256 == _sha256(BLOCK_NARRATIVE)
    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    assert report.content["narrative"] is None


def test_flag_on_block_writes_narrative_blocked_audit(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, BLOCK_LLM_RESULT)

    _generate(created["id"], token)

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    audit = db_session.query(AuditLog).filter_by(action="NARRATIVE_BLOCKED").one()
    assert audit.resource_type == "NarrativeGenerationAttempt"
    assert audit.resource_id == str(attempt.id)
    assert audit.reason == "measurement_not_in_snapshot"
    assert db_session.query(AuditLog).filter_by(action="NARRATIVE_QUARANTINED").count() == 0


def test_flag_on_mixed_block_and_wording_reasons_is_block(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(
        monkeypatch,
        NarrativeProviderResult(
            narrative="HbA1c 9.9%로 악화되었습니다.",
            cited_record_ids=[],
            mentioned_measurements=[MentionedMeasurement("HbA1c", 9.9, "%")],
            provider="LLM",
            model="test-model",
            version="1",
        ),
    )

    _generate(created["id"], token)

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.verdict == "BLOCK"
    assert attempt.reason_codes == ["measurement_not_in_snapshot", "banned_phrase_detected"]
    assert attempt.candidate_text is None
    audit = db_session.query(AuditLog).filter_by(action="NARRATIVE_BLOCKED").one()
    assert audit.reason == "measurement_not_in_snapshot,banned_phrase_detected"


# ============================== flag=true: PASS =================================


def test_flag_on_pass_saves_narrative_exactly_like_v1_and_records_pass_attempt(
    db_session, override_get_db, monkeypatch
):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, VALID_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 200
    assert response.json()["content"]["narrative"] == VALID_LLM_RESULT.narrative
    audit = db_session.query(AuditLog).filter_by(action="GENERATE_REPORT_NARRATIVE").one()
    assert audit.reason == "llm_generated_narrative"
    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.verdict == "PASS"
    assert attempt.reason_codes == []
    assert attempt.candidate_text is None
    assert attempt.narrative_sha256 == _sha256(VALID_LLM_RESULT.narrative)


def test_flag_on_mock_default_is_pass(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)

    response = _generate(created["id"], token)

    assert response.status_code == 200
    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.verdict == "PASS"
    assert attempt.provider == "DETERMINISTIC_MOCK"
