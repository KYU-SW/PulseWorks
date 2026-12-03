"""V2-3: 읽기 전용 AI 검토함(Review Queue) API.

GET /doctor/review-queue           - QUARANTINE attempt 목록(담당 환자만)
GET /doctor/review-queue/{id}      - QUARANTINE attempt 상세(원문 + 근거 요약)

DOCTOR 전용이고, 목록은 PatientAssignment로 범위를 좁히며 상세는
can_access_patient를 통과해야 한다. BLOCK/PASS attempt는 어디에도
나오지 않는다. 쓰기 엔드포인트(Accept/Reject/Hold)는 없다."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.models import AuditLog, ClinicalReport, NarrativeGenerationAttempt, Patient
from tests.test_generate_narrative_provider_router import (
    VALID_LLM_RESULT,
    _auth_header,
    _generate,
    _login,
)
from tests.test_narrative_quarantine_router import (
    BLOCK_LLM_RESULT,
    QUARANTINE_LLM_RESULT,
    QUARANTINE_NARRATIVE,
    _set_quarantine_flag,
    _setup,
    _use_provider,
)

client = TestClient(app)

ORTHOPEDIC_DOCTOR_EMAIL = "orthopedic.doctor@example.test"  # SYN-0001 미배정
PATIENT1_EMAIL = "patient1@example.test"
NURSE_EMAIL = "nurse1@example.test"
NOT_FOUND_MESSAGE = "검토 항목을 찾을 수 없거나 조회할 수 없습니다."


@pytest.fixture(autouse=True)
def _default_to_mock_settings(monkeypatch):
    monkeypatch.setattr(
        "app.services.narrative_providers.factory.get_settings",
        lambda: Settings(_env_file=None, narrative_provider="mock"),
    )


def _queue(token: str, **params):
    return client.get("/doctor/review-queue", params=params, headers=_auth_header(token))


def _detail(token: str, attempt_id: int):
    return client.get(f"/doctor/review-queue/{attempt_id}", headers=_auth_header(token))


def _attempts_of_each_verdict(db_session, monkeypatch) -> tuple[str, dict, dict[str, int]]:
    """같은 report에 QUARANTINE -> BLOCK -> PASS 순서로 attempt를 만든다
    (PASS가 narrative를 채우면 이후 생성은 멱등 분기로 끝나므로 마지막)."""
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    ids: dict[str, int] = {}
    for verdict, result in (
        ("QUARANTINE", QUARANTINE_LLM_RESULT),
        ("BLOCK", BLOCK_LLM_RESULT),
        ("PASS", VALID_LLM_RESULT),
    ):
        _use_provider(monkeypatch, result)
        _generate(created["id"], token)
        ids[verdict] = (
            db_session.query(NarrativeGenerationAttempt)
            .filter_by(verdict=verdict)
            .order_by(NarrativeGenerationAttempt.id.desc())
            .first()
            .id
        )
    return token, created, ids


def _insert_quarantine_attempt(db_session, created: dict, evidence_claims) -> NarrativeGenerationAttempt:
    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    attempt = NarrativeGenerationAttempt(
        report_id=report.id,
        patient_id=report.patient_id,
        requested_by_user_id=report.created_by_user_id,
        provider="LLM",
        provider_model="test-model",
        provider_version="1",
        verdict="QUARANTINE",
        reason_codes=["banned_phrase_detected"],
        narrative_sha256="b" * 64,
        candidate_text="직접 넣은 격리 원문",
        evidence_claims=evidence_claims,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(attempt)
    db_session.commit()
    return attempt


# ============================== 생성 시 근거 기록 ===============================


def test_generation_records_the_provider_evidence_claims(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, QUARANTINE_LLM_RESULT)

    _generate(created["id"], token)

    attempt = db_session.query(NarrativeGenerationAttempt).one()
    assert attempt.evidence_claims == {
        "cited_record_ids": [],
        "mentioned_measurements": [{"test_name": "HbA1c", "value": 7.2, "unit": "%"}],
        "mentioned_vital_signs": [],
    }


# ============================== 목록 =============================================


def test_list_returns_only_quarantine_attempts(db_session, override_get_db, monkeypatch):
    token, created, ids = _attempts_of_each_verdict(db_session, monkeypatch)

    response = _queue(token)

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [ids["QUARANTINE"]]
    assert body["total"] == 1


def test_list_excludes_block_and_pass(db_session, override_get_db, monkeypatch):
    token, _, ids = _attempts_of_each_verdict(db_session, monkeypatch)

    listed = {item["id"] for item in _queue(token).json()["items"]}

    assert ids["BLOCK"] not in listed
    assert ids["PASS"] not in listed


def test_list_item_fields(db_session, override_get_db, monkeypatch):
    token, created, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    patient = db_session.query(Patient).filter_by(id=created["patient_id"]).one()

    item = _queue(token).json()["items"][0]

    assert item["report_id"] == created["id"]
    assert item["patient_name"] == patient.full_name
    assert item["patient_mrn"] == "SYN-0001"
    assert item["encounter_id"] == created["encounter_id"]
    assert item["encounter_date"] == "2026-03-10"
    assert item["provider"] == "LLM"
    assert item["provider_model"] == "test-model"
    assert item["reason_codes"] == ["banned_phrase_detected"]
    assert item["evidence_grade"] == "FULL_MATCH"
    assert "candidate_text" not in item  # 원문은 상세에서만


def test_list_orders_newest_first_and_paginates(db_session, override_get_db, monkeypatch):
    token, created, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    newer = _insert_quarantine_attempt(db_session, created, evidence_claims=None)

    first_page = _queue(token, page=1, page_size=1).json()
    second_page = _queue(token, page=2, page_size=1).json()

    assert first_page["total"] == 2
    assert [i["id"] for i in first_page["items"]] == [newer.id]
    assert [i["id"] for i in second_page["items"]] == [ids["QUARANTINE"]]


def test_list_is_limited_to_assigned_patients(db_session, override_get_db, monkeypatch):
    _attempts_of_each_verdict(db_session, monkeypatch)
    other_doctor = _login(ORTHOPEDIC_DOCTOR_EMAIL)

    body = _queue(other_doctor).json()

    assert body["items"] == []
    assert body["total"] == 0


def test_list_shows_partial_and_ungraded_attempts(db_session, override_get_db, monkeypatch):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    partial = _insert_quarantine_attempt(
        db_session,
        created,
        {
            "cited_record_ids": ["lab_result:999999"],
            "mentioned_measurements": [{"test_name": "HbA1c", "value": 7.2, "unit": "%"}],
            "mentioned_vital_signs": [],
        },
    )
    ungraded = _insert_quarantine_attempt(db_session, created, evidence_claims=None)

    grades = {item["id"]: item["evidence_grade"] for item in _queue(token).json()["items"]}

    assert grades[partial.id] == "PARTIAL_MATCH"
    assert grades[ungraded.id] is None


# ============================== 상세 =============================================


def test_detail_returns_candidate_text_reasons_and_evidence(db_session, override_get_db, monkeypatch):
    token, created, ids = _attempts_of_each_verdict(db_session, monkeypatch)

    response = _detail(token, ids["QUARANTINE"])

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == ids["QUARANTINE"]
    assert body["report_id"] == created["id"]
    assert body["patient_mrn"] == "SYN-0001"
    assert body["candidate_text"] == QUARANTINE_NARRATIVE
    assert body["reason_codes"] == ["banned_phrase_detected"]
    assert body["provider"] == "LLM"
    assert body["provider_model"] == "test-model"
    assert body["provider_version"] == "1"
    assert body["created_at"]
    evidence = body["evidence"]
    assert evidence["grade"] == "FULL_MATCH"
    assert (evidence["matched_count"], evidence["total_count"]) == (1, 1)
    assert evidence["items"] == [
        {"kind": "lab", "reference": "HbA1c 7.2 %", "label": "HbA1c 7.2 %", "matched": True}
    ]


def test_detail_view_is_audited_without_candidate_text(db_session, override_get_db, monkeypatch):
    token, created, ids = _attempts_of_each_verdict(db_session, monkeypatch)

    _detail(token, ids["QUARANTINE"])

    audit = db_session.query(AuditLog).filter_by(action="VIEW_QUARANTINED_NARRATIVE").one()
    assert audit.resource_type == "NarrativeGenerationAttempt"
    assert audit.resource_id == str(ids["QUARANTINE"])
    assert audit.patient_id == created["patient_id"]
    assert QUARANTINE_NARRATIVE not in audit.reason


@pytest.mark.parametrize("verdict", ["BLOCK", "PASS"])
def test_detail_of_non_quarantine_attempt_is_404(db_session, override_get_db, monkeypatch, verdict):
    token, _, ids = _attempts_of_each_verdict(db_session, monkeypatch)

    response = _detail(token, ids[verdict])

    assert response.status_code == 404
    assert response.json() == {"detail": NOT_FOUND_MESSAGE}


def test_detail_of_missing_attempt_is_404(db_session, override_get_db, monkeypatch):
    token, _, _ = _attempts_of_each_verdict(db_session, monkeypatch)
    assert _detail(token, 999999).status_code == 404


def test_detail_of_unassigned_patient_is_404_and_not_audited(db_session, override_get_db, monkeypatch):
    _, _, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    other_doctor = _login(ORTHOPEDIC_DOCTOR_EMAIL)

    response = _detail(other_doctor, ids["QUARANTINE"])

    assert response.status_code == 404
    assert response.json() == {"detail": NOT_FOUND_MESSAGE}
    assert db_session.query(AuditLog).filter_by(action="VIEW_QUARANTINED_NARRATIVE").count() == 0


# ============================== 권한 =============================================


@pytest.mark.parametrize("email", [PATIENT1_EMAIL, NURSE_EMAIL])
def test_non_doctor_roles_are_forbidden(db_session, override_get_db, monkeypatch, email):
    _, _, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    token = _login(email)

    assert _queue(token).status_code == 403
    assert _detail(token, ids["QUARANTINE"]).status_code == 403


def test_patient_gets_403_without_any_candidate_text(db_session, override_get_db, monkeypatch):
    _, _, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    token = _login(PATIENT1_EMAIL)

    for response in (_queue(token), _detail(token, ids["QUARANTINE"])):
        assert response.status_code == 403
        assert QUARANTINE_NARRATIVE not in response.text


def test_unauthenticated_requests_are_rejected(db_session, override_get_db, monkeypatch):
    # 프로젝트 공통 규칙(tests/test_auth.py): 헤더가 없으면 FastAPI의 필수
    # Header()가 422, 잘못된 토큰은 401 - 둘 다 "인증 없음으로 거부"다.
    _, _, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    paths = ["/doctor/review-queue", f"/doctor/review-queue/{ids['QUARANTINE']}"]

    for path in paths:
        missing = client.get(path)
        invalid = client.get(path, headers={"Authorization": "Bearer not-a-real-token"})
        assert missing.status_code in (401, 422)
        assert QUARANTINE_NARRATIVE not in missing.text
        assert invalid.status_code == 401


# ============================== 읽기 전용 ========================================


def test_review_queue_routes_are_reads_plus_the_three_v2_4_decisions():
    # V2-3에서는 GET만 있었다. V2-4가 결정(accept/reject/hold) POST 3개만
    # 추가한다 - PATCH/PUT/DELETE나 보고서 내용을 받는 경로는 없다.
    routes = {
        (method, route.path)
        for route in app.routes
        if getattr(route, "path", "").startswith("/doctor/review-queue")
        for method in route.methods
    }
    assert routes == {
        ("GET", "/doctor/review-queue"),
        ("GET", "/doctor/review-queue/{attempt_id}"),
        ("POST", "/doctor/review-queue/{attempt_id}/accept"),
        ("POST", "/doctor/review-queue/{attempt_id}/reject"),
        ("POST", "/doctor/review-queue/{attempt_id}/hold"),
    }


def test_reading_the_queue_changes_no_attempt_or_report(db_session, override_get_db, monkeypatch):
    token, created, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    db_session.refresh(report)  # 비교 기준을 DB에서 읽은 값으로 맞춘다(SQLite tz 저장 특성)
    report_before =(dict(report.content), report.status, report.reviewed_at, report.last_modified_at)
    attempts_before = [
        (a.id, a.verdict, a.candidate_text, a.reason_codes)
        for a in db_session.query(NarrativeGenerationAttempt).order_by(NarrativeGenerationAttempt.id)
    ]

    _queue(token)
    _detail(token, ids["QUARANTINE"])

    db_session.refresh(report)
    assert (report.content, report.status, report.reviewed_at, report.last_modified_at) == report_before
    assert [
        (a.id, a.verdict, a.candidate_text, a.reason_codes)
        for a in db_session.query(NarrativeGenerationAttempt).order_by(NarrativeGenerationAttempt.id)
    ] == attempts_before
