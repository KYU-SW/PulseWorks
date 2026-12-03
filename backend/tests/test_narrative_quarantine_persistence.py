"""V2-2: QUARANTINE Persistence.

flag=true일 때 QUARANTINE 결과는 NarrativeGenerationAttempt에만 저장되고,
ClinicalReport(content/status/reviewed_at/last_modified)와 AiSummary는
절대 바뀌지 않는다. 격리 원문은 환자 API, 환자 스키마,
ClinicalReport.content 어디로도 흘러가지 않는다(sentinel 회귀).

트랜잭션 경계: flag=true에서 쓰기 직전에 report 행을 잠그고
(SELECT ... FOR UPDATE) 상태를 다시 확인한 뒤, attempt + 감사 로그
(+ PASS면 content/AiSummary)를 한 번의 commit으로 남긴다. 중간에
실패하면 전부 rollback된다 - 부분 성공이 없다."""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.models import (
    AiSummary,
    AuditLog,
    ClinicalReport,
    ClinicalReportStatus,
    NarrativeGenerationAttempt,
)
from app.schemas.clinical_report import ReportContentSnapshot
from app.schemas.patient_report import PatientClinicalReportDetail, PatientReportListItem
from app.services.narrative_providers.base import (
    MentionedMeasurement,
    NarrativeProvider,
    NarrativeProviderResult,
)
from tests.test_generate_narrative_provider_router import (
    VALID_LLM_RESULT,
    _FakeProvider,
    _auth_header,
    _generate,
    _login,
)
from tests.test_narrative_quarantine_router import (
    BLOCK_LLM_RESULT,
    QUARANTINE_LLM_RESULT,
    QUARANTINE_NARRATIVE,
    VALIDATION_FAILED_MESSAGE,
    _set_quarantine_flag,
    _setup,
    _sha256,
    _use_provider,
)

client = TestClient(app)

PATIENT1_EMAIL = "patient1@example.test"  # SYN-0001 본인
SENTINEL = "ZQX-QUARANTINE-SENTINEL-4F2A"
SENTINEL_NARRATIVE = f"HbA1c 7.2%로 상태가 악화되었습니다. {SENTINEL}"
SENTINEL_LLM_RESULT = NarrativeProviderResult(
    narrative=SENTINEL_NARRATIVE,
    cited_record_ids=[],
    mentioned_measurements=[MentionedMeasurement("HbA1c", 7.2, "%")],
    provider="LLM",
    model="test-model",
    version="1",
)
ATTEMPT_ONLY_FIELDS = {"candidate_text", "reason_codes", "narrative_sha256", "verdict"}


@pytest.fixture(autouse=True)
def _default_to_mock_settings(monkeypatch):
    monkeypatch.setattr(
        "app.services.narrative_providers.factory.get_settings",
        lambda: Settings(_env_file=None, narrative_provider="mock"),
    )


def _report_row(db_session, report_id: int) -> ClinicalReport:
    report = db_session.query(ClinicalReport).filter_by(id=report_id).one()
    db_session.refresh(report)
    return report


def _snapshot_of(report: ClinicalReport) -> dict:
    return {
        "content": report.content,
        "status": report.status,
        "reviewed_at": report.reviewed_at,
        "reviewed_by_user_id": report.reviewed_by_user_id,
        "last_modified_at": report.last_modified_at,
        "last_modified_by_user_id": report.last_modified_by_user_id,
    }


def _quarantine(db_session, monkeypatch, result=QUARANTINE_LLM_RESULT):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    before = _snapshot_of(_report_row(db_session, created["id"]))
    ai_summary_before = db_session.query(AiSummary).count()
    _use_provider(monkeypatch, result)
    response = _generate(created["id"], token)
    return token, created, response, before, ai_summary_before


# ======================= 1~7: QUARANTINE 저장 계약 =============================


def test_1_quarantine_verdict_creates_exactly_one_attempt(db_session, override_get_db, monkeypatch):
    _, created, response, _, _ = _quarantine(db_session, monkeypatch)

    assert response.status_code == 502
    attempts = db_session.query(NarrativeGenerationAttempt).all()
    assert len(attempts) == 1
    assert attempts[0].verdict == "QUARANTINE"
    assert attempts[0].report_id == created["id"]


def test_2_quarantine_stores_candidate_text_and_its_sha256(db_session, override_get_db, monkeypatch):
    _quarantine(db_session, monkeypatch)

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.candidate_text == QUARANTINE_NARRATIVE
    assert attempt.narrative_sha256 == _sha256(QUARANTINE_NARRATIVE)


def test_3_quarantine_stores_reason_codes(db_session, override_get_db, monkeypatch):
    _quarantine(
        db_session,
        monkeypatch,
        NarrativeProviderResult(
            narrative="HbA1c 7.2%로 악화되었습니다 (E1).",
            cited_record_ids=[],
            mentioned_measurements=[MentionedMeasurement("HbA1c", 7.2, "%")],
            provider="LLM",
            model="test-model",
            version="1",
        ),
    )

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.verdict == "QUARANTINE"
    assert attempt.reason_codes == ["banned_phrase_detected", "evidence_tag_leaked_into_narrative"]


def test_4_quarantine_never_changes_report_content(db_session, override_get_db, monkeypatch):
    _, created, _, before, _ = _quarantine(db_session, monkeypatch)

    report = _report_row(db_session, created["id"])
    assert report.content == before["content"]
    assert report.content["narrative"] is None
    assert report.last_modified_at == before["last_modified_at"]
    assert report.last_modified_by_user_id == before["last_modified_by_user_id"]


def test_5_quarantine_never_creates_ai_summary(db_session, override_get_db, monkeypatch):
    _, _, _, _, ai_summary_before = _quarantine(db_session, monkeypatch)

    assert db_session.query(AiSummary).count() == ai_summary_before


def test_6_quarantine_keeps_report_status_and_review_fields(db_session, override_get_db, monkeypatch):
    _, created, _, before, _ = _quarantine(db_session, monkeypatch)

    report = _report_row(db_session, created["id"])
    assert report.status == ClinicalReportStatus.DRAFT
    assert report.status == before["status"]
    assert report.reviewed_at is None
    assert report.reviewed_by_user_id is None


def test_7_quarantine_writes_one_audit_row_pointing_at_the_attempt(db_session, override_get_db, monkeypatch):
    _, created, _, _, _ = _quarantine(db_session, monkeypatch)

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    audits = db_session.query(AuditLog).filter_by(action="NARRATIVE_QUARANTINED").all()
    assert len(audits) == 1
    assert audits[0].resource_type == "NarrativeGenerationAttempt"
    assert audits[0].resource_id == str(attempt.id)
    assert audits[0].patient_id == created["patient_id"]
    assert QUARANTINE_NARRATIVE not in audits[0].reason


# ======================= 8: flag=false =========================================


def test_8_flag_off_quarantine_reason_creates_no_attempt_and_no_audit(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, False)
    token, created = _setup(db_session)
    audit_before = db_session.query(AuditLog).count()
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 502
    assert response.json() == {"detail": VALIDATION_FAILED_MESSAGE}
    assert db_session.query(NarrativeGenerationAttempt).count() == 0
    assert db_session.query(AuditLog).count() == audit_before


# ======================= 9~10: PASS/BLOCK 회귀 =================================


def test_9_pass_regression_content_ai_summary_and_success_response(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    ai_summary_before = db_session.query(AiSummary).count()
    _use_provider(monkeypatch, VALID_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == set(created)  # 응답 필드 구성은 V1 그대로(breaking change 없음)
    assert body["content"]["narrative"] == VALID_LLM_RESULT.narrative
    assert db_session.query(AiSummary).count() == ai_summary_before + 1
    report = _report_row(db_session, created["id"])
    assert report.content["narrative"] == VALID_LLM_RESULT.narrative
    assert report.status == ClinicalReportStatus.DRAFT


def test_10_block_regression_writes_no_candidate_text_and_changes_nothing(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    before = _snapshot_of(_report_row(db_session, created["id"]))
    ai_summary_before = db_session.query(AiSummary).count()
    _use_provider(monkeypatch, BLOCK_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 502
    assert response.json() == {"detail": VALIDATION_FAILED_MESSAGE}
    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.verdict == "BLOCK"
    assert attempt.candidate_text is None
    assert _snapshot_of(_report_row(db_session, created["id"])) == before
    assert db_session.query(AiSummary).count() == ai_summary_before


# ======================= 트랜잭션 경계(부분 성공 없음) =========================


def _fail_audit(*args, **kwargs):
    raise RuntimeError("simulated audit write failure")


def test_quarantine_is_all_or_nothing_when_audit_write_fails(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    before = _snapshot_of(_report_row(db_session, created["id"]))
    audit_before = db_session.query(AuditLog).count()
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)
    monkeypatch.setattr("app.routers.clinical_reports.write_audit_log", _fail_audit)

    response = _generate(created["id"], token)

    assert response.status_code == 500
    assert db_session.query(NarrativeGenerationAttempt).count() == 0
    assert db_session.query(AuditLog).count() == audit_before
    assert _snapshot_of(_report_row(db_session, created["id"])) == before


def test_pass_is_all_or_nothing_when_audit_write_fails(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    before = _snapshot_of(_report_row(db_session, created["id"]))
    ai_summary_before = db_session.query(AiSummary).count()
    _use_provider(monkeypatch, VALID_LLM_RESULT)
    monkeypatch.setattr("app.routers.clinical_reports.write_audit_log", _fail_audit)

    response = _generate(created["id"], token)

    assert response.status_code == 500
    assert db_session.query(NarrativeGenerationAttempt).count() == 0
    assert db_session.query(AiSummary).count() == ai_summary_before
    assert _snapshot_of(_report_row(db_session, created["id"])) == before


class _ConcurrentWriterProvider(NarrativeProvider):
    """provider 호출(실제로는 수 초~수십 초 걸리는 LLM) 도중에 다른
    요청이 같은 report를 먼저 바꿔 commit한 상황을 흉내 낸다."""

    def __init__(self, db_session, report_id: int, mutate, result: NarrativeProviderResult):
        self._db = db_session
        self._report_id = report_id
        self._mutate = mutate
        self._result = result

    def generate(self, snapshot):
        report = self._db.query(ClinicalReport).filter_by(id=self._report_id).one()
        self._mutate(report)
        self._db.commit()
        return self._result


def _approve_concurrently(report: ClinicalReport) -> None:
    from datetime import datetime, timezone

    report.status = ClinicalReportStatus.APPROVED
    report.reviewed_by_user_id = report.created_by_user_id
    report.reviewed_at = datetime.now(timezone.utc)


def _use_concurrent_provider(monkeypatch, db_session, report_id, mutate, result):
    provider = _ConcurrentWriterProvider(db_session, report_id, mutate, result)
    monkeypatch.setattr("app.routers.clinical_reports.get_narrative_provider", lambda: provider)


def test_pass_never_overwrites_a_report_approved_during_generation(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    ai_summary_before = db_session.query(AiSummary).count()
    _use_concurrent_provider(monkeypatch, db_session, created["id"], _approve_concurrently, VALID_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 409
    report = _report_row(db_session, created["id"])
    assert report.status == ClinicalReportStatus.APPROVED
    assert report.content["narrative"] is None
    assert db_session.query(AiSummary).count() == ai_summary_before
    assert db_session.query(AuditLog).filter_by(action="GENERATE_REPORT_NARRATIVE").count() == 0
    assert db_session.query(NarrativeGenerationAttempt).count() == 0


def test_pass_never_overwrites_a_narrative_written_during_generation(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    ai_summary_before = db_session.query(AiSummary).count()

    def _write_narrative(report: ClinicalReport) -> None:
        content = dict(report.content)
        content["narrative"] = "먼저 저장된 설명문"
        report.content = content

    _use_concurrent_provider(monkeypatch, db_session, created["id"], _write_narrative, VALID_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 200
    assert response.json()["content"]["narrative"] == "먼저 저장된 설명문"
    assert _report_row(db_session, created["id"]).content["narrative"] == "먼저 저장된 설명문"
    assert db_session.query(AiSummary).count() == ai_summary_before
    assert db_session.query(NarrativeGenerationAttempt).count() == 0


def test_quarantine_during_concurrent_approval_records_attempt_but_leaves_report_alone(
    db_session, override_get_db, monkeypatch
):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_concurrent_provider(monkeypatch, db_session, created["id"], _approve_concurrently, QUARANTINE_LLM_RESULT)

    response = _generate(created["id"], token)

    assert response.status_code == 502
    report = _report_row(db_session, created["id"])
    approved_at = report.reviewed_at
    assert report.status == ClinicalReportStatus.APPROVED
    assert report.content["narrative"] is None
    assert approved_at is not None
    assert db_session.query(NarrativeGenerationAttempt).one().verdict == "QUARANTINE"


def test_report_lock_statement_renders_for_update_on_postgresql():
    """SQLite dialect는 FOR UPDATE를 렌더링하지 않으므로, 실제 운영 DB
    (PostgreSQL)에서 잠금 SQL이 나오는지는 dialect를 지정해 확인한다."""
    from sqlalchemy.dialects import postgresql

    from app.routers.clinical_reports import _report_for_update_statement

    sql = str(_report_for_update_statement(1).compile(dialect=postgresql.dialect()))
    assert "FROM clinical_reports" in sql
    assert sql.rstrip().endswith("FOR UPDATE")


@pytest.mark.parametrize(
    "result, insert_table",
    [(QUARANTINE_LLM_RESULT, "narrative_generation_attempts"), (VALID_LLM_RESULT, "ai_summaries")],
    ids=["quarantine", "pass"],
)
def test_report_row_is_reread_after_provider_returns_and_before_any_write(
    db_session, override_get_db, monkeypatch, result, insert_table
):
    from sqlalchemy import event

    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    statements: list[str] = []

    class _MarkingProvider(NarrativeProvider):
        def generate(self, snapshot):
            statements.append("-- provider returned")
            return result

    monkeypatch.setattr("app.routers.clinical_reports.get_narrative_provider", lambda: _MarkingProvider())

    def _capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _capture)
    try:
        _generate(created["id"], token)
    finally:
        event.remove(engine, "before_cursor_execute", _capture)

    provider_index = statements.index("-- provider returned")
    reread_index = next(
        i for i, s in enumerate(statements)
        if i > provider_index and s.lstrip().upper().startswith("SELECT") and "FROM clinical_reports" in s
    )
    first_write_index = next(
        i for i, s in enumerate(statements)
        if i > provider_index and s.lstrip().upper().startswith(("INSERT", "UPDATE"))
    )
    assert reread_index < first_write_index
    assert any(f"INSERT INTO {insert_table}" in s for s in statements[first_write_index:])


# ======================= 환자 노출 차단(sentinel) ==============================


def _approve_with_clinician_narrative(token: str, report_id: int) -> None:
    patch = client.patch(
        f"/reports/{report_id}", json={"narrative": "의사가 직접 작성한 설명문입니다."}, headers=_auth_header(token)
    )
    assert patch.status_code == 200
    approve = client.post(f"/reports/{report_id}/approve", headers=_auth_header(token))
    assert approve.status_code == 200


def test_quarantined_sentinel_is_stored_only_in_the_attempt_table(db_session, override_get_db, monkeypatch):
    token, created, response, _, _ = _quarantine(db_session, monkeypatch, SENTINEL_LLM_RESULT)

    # 양성 대조: sentinel은 실제로 저장됐다.
    assert db_session.query(NarrativeGenerationAttempt).one().candidate_text == SENTINEL_NARRATIVE
    assert SENTINEL not in response.text
    for report in db_session.query(ClinicalReport).all():
        assert SENTINEL not in json.dumps(report.content, ensure_ascii=False)
    for summary in db_session.query(AiSummary).all():
        assert SENTINEL not in summary.summary_text
    for audit in db_session.query(AuditLog).all():
        assert SENTINEL not in audit.reason


def test_quarantined_sentinel_never_reaches_patient_api(db_session, override_get_db, monkeypatch):
    token, created, _, _, _ = _quarantine(db_session, monkeypatch, SENTINEL_LLM_RESULT)
    _approve_with_clinician_narrative(token, created["id"])
    patient_token = _login(PATIENT1_EMAIL)

    listing = client.get("/patient/reports", headers=_auth_header(patient_token))
    detail = client.get(f"/patient/reports/{created['id']}", headers=_auth_header(patient_token))

    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()] == [created["id"]]
    assert detail.status_code == 200
    assert detail.json()["narrative"] == "의사가 직접 작성한 설명문입니다."
    assert listing.text.count(SENTINEL) == 0
    assert detail.text.count(SENTINEL) == 0
    for field in ATTEMPT_ONLY_FIELDS:
        assert field not in detail.json()


def test_quarantined_sentinel_never_reaches_doctor_report_or_timeline(db_session, override_get_db, monkeypatch):
    token, created, _, _, _ = _quarantine(db_session, monkeypatch, SENTINEL_LLM_RESULT)

    report = client.get(f"/reports/{created['id']}", headers=_auth_header(token))
    timeline = client.get(f"/patients/{created['patient_id']}/timeline", headers=_auth_header(token))

    assert report.status_code == 200
    assert timeline.status_code == 200
    assert report.text.count(SENTINEL) == 0
    assert timeline.text.count(SENTINEL) == 0


def test_patient_and_content_schemas_have_no_attempt_fields():
    for schema in (PatientClinicalReportDetail, PatientReportListItem, ReportContentSnapshot):
        assert ATTEMPT_ONLY_FIELDS.isdisjoint(schema.model_fields)
