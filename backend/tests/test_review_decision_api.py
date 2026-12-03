"""V2-4: AI 검토함 Decision Workflow(Accept / Reject / Hold).

가장 중요한 원칙: Accept는 "AI 제안을 참고 대상으로 채택한다"는 의사
표시일 뿐이다. 어떤 결정도 ClinicalReport(content/status/reviewed_at/
last_modified)나 AiSummary를 바꾸지 않는다 - 실제 보고서 내용 변경은
기존 의사 편집(PATCH /reports/{id}) 경로로만 가능하다.

상태 전이:
  PENDING -> ACCEPTED | REJECTED | ON_HOLD
  ON_HOLD -> ACCEPTED | REJECTED
  ACCEPTED, REJECTED는 최종 상태(이후 모든 결정은 409)."""

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.main import app
from app.models import (
    AiSummary,
    AuditLog,
    ClinicalReport,
    NarrativeGenerationAttempt,
    User,
)
from tests.test_generate_narrative_provider_router import ENDOCRINE_DOCTOR_EMAIL, _auth_header, _login
from tests.test_narrative_quarantine_persistence import SENTINEL, SENTINEL_LLM_RESULT
from tests.test_narrative_quarantine_router import _set_quarantine_flag, _setup, _use_provider
from tests.test_review_queue_api import (
    NOT_FOUND_MESSAGE,
    NURSE_EMAIL,
    ORTHOPEDIC_DOCTOR_EMAIL,
    PATIENT1_EMAIL,
    _attempts_of_each_verdict,
    _insert_quarantine_attempt,
)
from tests.test_generate_narrative_provider_router import _generate

client = TestClient(app)

ALREADY_DECIDED_MESSAGE = "이미 검토가 완료된 항목이거나 지금 상태에서 할 수 없는 결정입니다."


@pytest.fixture(autouse=True)
def _default_to_mock_settings(monkeypatch):
    monkeypatch.setattr(
        "app.services.narrative_providers.factory.get_settings",
        lambda: Settings(_env_file=None, narrative_provider="mock"),
    )


def _decide(token: str, attempt_id: int, action: str, body: dict | None = None):
    kwargs = {"headers": _auth_header(token)}
    if body is not None:
        kwargs["json"] = body
    return client.post(f"/doctor/review-queue/{attempt_id}/{action}", **kwargs)


def _accept(token, attempt_id, note=None):
    return _decide(token, attempt_id, "accept", {} if note is None else {"note": note})


def _reject(token, attempt_id, reason="근거가 불충분함"):
    return _decide(token, attempt_id, "reject", {"reason": reason})


def _hold(token, attempt_id, reason="담당 교수 확인 필요"):
    return _decide(token, attempt_id, "hold", {"reason": reason})


def _attempt(db_session, attempt_id: int) -> NarrativeGenerationAttempt:
    attempt = db_session.query(NarrativeGenerationAttempt).filter_by(id=attempt_id).one()
    db_session.refresh(attempt)
    return attempt


def _report_state(db_session, report_id: int) -> tuple:
    report = db_session.query(ClinicalReport).filter_by(id=report_id).one()
    db_session.refresh(report)
    return (
        json.dumps(report.content, sort_keys=True, ensure_ascii=False),
        report.status,
        report.reviewed_at,
        report.reviewed_by_user_id,
        report.last_modified_at,
        report.last_modified_by_user_id,
    )


def _doctor_id(db_session) -> int:
    return db_session.query(User).filter_by(email=ENDOCRINE_DOCTOR_EMAIL).one().id


@pytest.fixture
def quarantined(db_session, override_get_db, monkeypatch):
    token, created, ids = _attempts_of_each_verdict(db_session, monkeypatch)
    return token, created, ids["QUARANTINE"], ids


# ============================== 1~3: 성공 =======================================


def test_new_quarantine_attempt_starts_pending(db_session, quarantined):
    _, _, attempt_id, _ = quarantined
    attempt = _attempt(db_session, attempt_id)
    assert attempt.review_status == "PENDING"
    assert attempt.reviewed_by_user_id is None
    assert attempt.review_updated_at is None


def test_1_accept_succeeds_and_returns_status_time_and_reviewer(db_session, quarantined):
    token, _, attempt_id, _ = quarantined

    response = _accept(token, attempt_id, note="다음 진료 때 참고")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == attempt_id
    assert body["review_status"] == "ACCEPTED"
    assert body["reviewed_by"] == _doctor_id(db_session)
    assert body["updated_at"]
    assert body["review_note"] == "다음 진료 때 참고"
    attempt = _attempt(db_session, attempt_id)
    assert attempt.review_status == "ACCEPTED"
    assert attempt.review_note == "다음 진료 때 참고"
    assert attempt.reviewed_by_user_id == _doctor_id(db_session)
    assert attempt.review_updated_at is not None


@pytest.mark.parametrize("body", [{}, {"note": None}, {"note": "   "}], ids=["empty", "null", "blank"])
def test_accept_note_is_optional(db_session, quarantined, body):
    token, _, attempt_id, _ = quarantined

    response = _decide(token, attempt_id, "accept", body)

    assert response.status_code == 200
    assert response.json()["review_note"] is None


def test_accept_without_any_body_is_allowed(db_session, quarantined):
    token, _, attempt_id, _ = quarantined
    assert _decide(token, attempt_id, "accept").status_code == 200


def test_2_reject_succeeds_and_stores_the_reason(db_session, quarantined):
    token, _, attempt_id, _ = quarantined

    response = _reject(token, attempt_id, reason="수치 해석이 과도함")

    assert response.status_code == 200
    assert response.json()["review_status"] == "REJECTED"
    assert _attempt(db_session, attempt_id).review_note == "수치 해석이 과도함"


def test_3_hold_succeeds_and_stores_the_hold_reason(db_session, quarantined):
    token, _, attempt_id, _ = quarantined

    response = _hold(token, attempt_id, reason="담당 교수 확인 필요")

    assert response.status_code == 200
    body = response.json()
    assert body["review_status"] == "ON_HOLD"
    assert body["hold_reason"] == "담당 교수 확인 필요"
    attempt = _attempt(db_session, attempt_id)
    assert attempt.hold_reason == "담당 교수 확인 필요"
    assert attempt.review_note is None


@pytest.mark.parametrize("action", ["reject", "hold"])
@pytest.mark.parametrize("body", [{}, {"reason": None}, {"reason": "   "}], ids=["missing", "null", "blank"])
def test_reject_and_hold_require_a_reason(db_session, quarantined, action, body):
    token, _, attempt_id, _ = quarantined

    response = _decide(token, attempt_id, action, body)

    assert response.status_code == 422
    assert _attempt(db_session, attempt_id).review_status == "PENDING"


def test_unknown_request_fields_are_rejected(db_session, quarantined):
    token, _, attempt_id, _ = quarantined
    response = _decide(token, attempt_id, "accept", {"note": "x", "narrative": "보고서에 넣어줘"})
    assert response.status_code == 422


# ============================== 4: 권한 ==========================================


@pytest.mark.parametrize("email", [PATIENT1_EMAIL, NURSE_EMAIL])
@pytest.mark.parametrize("action", ["accept", "reject", "hold"])
def test_4_non_doctor_roles_get_403(db_session, quarantined, email, action):
    _, _, attempt_id, _ = quarantined
    token = _login(email)

    response = _decide(token, attempt_id, action, {"reason": "x"} if action != "accept" else {})

    assert response.status_code == 403
    assert _attempt(db_session, attempt_id).review_status == "PENDING"


@pytest.mark.parametrize("action", ["accept", "reject", "hold"])
def test_4_unassigned_doctor_gets_404_and_nothing_changes(db_session, quarantined, action):
    _, _, attempt_id, _ = quarantined
    audit_before = db_session.query(AuditLog).count()
    token = _login(ORTHOPEDIC_DOCTOR_EMAIL)

    response = _decide(token, attempt_id, action, {"reason": "x"} if action != "accept" else {})

    assert response.status_code == 404
    assert response.json() == {"detail": NOT_FOUND_MESSAGE}
    assert _attempt(db_session, attempt_id).review_status == "PENDING"
    assert db_session.query(AuditLog).count() == audit_before + 1  # 로그인 감사 로그 1건뿐


@pytest.mark.parametrize("verdict", ["BLOCK", "PASS"])
def test_non_quarantine_attempts_cannot_be_decided(db_session, quarantined, verdict):
    token, _, _, ids = quarantined

    response = _accept(token, ids[verdict])

    assert response.status_code == 404
    assert _attempt(db_session, ids[verdict]).review_status == "PENDING"


def test_missing_attempt_is_404(db_session, quarantined):
    token, _, _, _ = quarantined
    assert _accept(token, 999999).status_code == 404


# ============================== 5~6: 상태 전이 ===================================


@pytest.mark.parametrize("final_action, final_status", [("accept", "ACCEPTED"), ("reject", "REJECTED")])
def test_5_on_hold_can_move_to_accepted_or_rejected(db_session, quarantined, final_action, final_status):
    token, _, attempt_id, _ = quarantined
    _hold(token, attempt_id, reason="보류 사유")

    response = _decide(token, attempt_id, final_action, {"reason": "최종 사유"} if final_action == "reject" else {})

    assert response.status_code == 200
    attempt = _attempt(db_session, attempt_id)
    assert attempt.review_status == final_status
    assert attempt.hold_reason == "보류 사유"  # 보류 사유는 최종 결정 후에도 남는다


def test_5_on_hold_cannot_be_held_again(db_session, quarantined):
    token, _, attempt_id, _ = quarantined
    _hold(token, attempt_id)

    response = _hold(token, attempt_id, reason="또 보류")

    assert response.status_code == 409
    assert response.json() == {"detail": ALREADY_DECIDED_MESSAGE}
    assert _attempt(db_session, attempt_id).hold_reason == "담당 교수 확인 필요"


@pytest.mark.parametrize("first", ["accept", "reject"])
@pytest.mark.parametrize("second", ["accept", "reject", "hold"])
def test_6_final_states_cannot_be_changed(db_session, quarantined, first, second):
    token, _, attempt_id, _ = quarantined
    _decide(token, attempt_id, first, {"reason": "첫 결정"} if first == "reject" else {})
    decided = _attempt(db_session, attempt_id)
    before = (decided.review_status, decided.review_note, decided.review_updated_at)
    audit_before = db_session.query(AuditLog).count()

    response = _decide(token, attempt_id, second, {"reason": "두 번째"} if second != "accept" else {})

    assert response.status_code == 409
    after = _attempt(db_session, attempt_id)
    assert (after.review_status, after.review_note, after.review_updated_at) == before
    assert db_session.query(AuditLog).count() == audit_before


def test_decision_locks_the_attempt_row_on_postgresql():
    from sqlalchemy.dialects import postgresql

    from app.routers.review_queue import _attempt_for_update_statement

    sql = str(_attempt_for_update_statement(1).compile(dialect=postgresql.dialect()))
    assert "FROM narrative_generation_attempts" in sql
    assert sql.rstrip().endswith("FOR UPDATE")


# ============================== 7: 감사 로그 =====================================


@pytest.mark.parametrize(
    "action, audit_action, new_status",
    [
        ("accept", "ACCEPT_QUARANTINED_NARRATIVE", "ACCEPTED"),
        ("reject", "REJECT_QUARANTINED_NARRATIVE", "REJECTED"),
        ("hold", "HOLD_QUARANTINED_NARRATIVE", "ON_HOLD"),
    ],
)
def test_7_each_decision_writes_one_audit_row_with_codes_and_status_only(
    db_session, quarantined, action, audit_action, new_status
):
    token, created, attempt_id, _ = quarantined
    free_text = "의사가 입력한 자유 서술 사유"

    _decide(token, attempt_id, action, {"note": free_text} if action == "accept" else {"reason": free_text})

    audits = db_session.query(AuditLog).filter_by(action=audit_action).all()
    assert len(audits) == 1
    audit = audits[0]
    assert audit.resource_type == "NarrativeGenerationAttempt"
    assert audit.resource_id == str(attempt_id)
    assert audit.patient_id == created["patient_id"]
    assert audit.reason == f"PENDING->{new_status}|banned_phrase_detected"
    assert free_text not in audit.reason
    assert _attempt(db_session, attempt_id).candidate_text not in audit.reason


# ============================== 8~9: 보고서·AiSummary 불변 =======================


@pytest.mark.parametrize("path", [["accept"], ["reject"], ["hold"], ["hold", "accept"], ["hold", "reject"]])
def test_8_9_decisions_never_change_clinical_report_or_ai_summary(db_session, quarantined, path):
    token, created, attempt_id, _ = quarantined
    report_before = _report_state(db_session, created["id"])
    ai_summary_before = [(s.id, s.summary_text, s.status) for s in db_session.query(AiSummary).order_by(AiSummary.id)]
    candidate_text = _attempt(db_session, attempt_id).candidate_text

    for action in path:
        assert _decide(token, attempt_id, action, {"reason": "사유"} if action != "accept" else {}).status_code == 200

    assert _report_state(db_session, created["id"]) == report_before
    assert [
        (s.id, s.summary_text, s.status) for s in db_session.query(AiSummary).order_by(AiSummary.id)
    ] == ai_summary_before
    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    assert candidate_text not in json.dumps(report.content, ensure_ascii=False)


def test_accept_does_not_touch_a_draft_report_with_no_narrative(db_session, override_get_db, monkeypatch):
    """PASS 없이 QUARANTINE만 있던 보고서 - Accept 후에도 narrative는
    여전히 비어 있다(자동 승격 없음)."""
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, SENTINEL_LLM_RESULT)
    _generate(created["id"], token)
    attempt = db_session.query(NarrativeGenerationAttempt).one()

    assert _accept(token, attempt.id).status_code == 200

    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    db_session.refresh(report)
    assert report.content["narrative"] is None
    assert report.status.value == "DRAFT"
    assert db_session.query(AiSummary).count() == 0


# ============================== 10: 환자 노출 없음 ===============================


@pytest.mark.parametrize("path", [["accept"], ["reject"], ["hold"], ["hold", "accept"]])
def test_10_sentinel_never_reaches_patient_after_any_decision(db_session, override_get_db, monkeypatch, path):
    _set_quarantine_flag(monkeypatch, True)
    token, created = _setup(db_session)
    _use_provider(monkeypatch, SENTINEL_LLM_RESULT)
    _generate(created["id"], token)
    attempt = db_session.query(NarrativeGenerationAttempt).one()
    for action in path:
        _decide(token, attempt.id, action, {"reason": "사유"} if action != "accept" else {})

    # 의사가 기존 PATCH 경로로 직접 쓴 설명문으로 승인해야만 환자에게 공개된다.
    client.patch(f"/reports/{created['id']}", json={"narrative": "의사가 직접 작성한 설명문입니다."}, headers=_auth_header(token))
    client.post(f"/reports/{created['id']}/approve", headers=_auth_header(token))
    patient_token = _login(PATIENT1_EMAIL)
    listing = client.get("/patient/reports", headers=_auth_header(patient_token))
    detail = client.get(f"/patient/reports/{created['id']}", headers=_auth_header(patient_token))

    assert detail.status_code == 200
    assert detail.json()["narrative"] == "의사가 직접 작성한 설명문입니다."
    assert SENTINEL not in listing.text
    assert SENTINEL not in detail.text
    for report in db_session.query(ClinicalReport).all():
        assert SENTINEL not in json.dumps(report.content, ensure_ascii=False)
    for summary in db_session.query(AiSummary).all():
        assert SENTINEL not in summary.summary_text
    for audit in db_session.query(AuditLog).all():
        assert SENTINEL not in audit.reason


# ============================== 목록 필터·상세 표시 ==============================


def test_list_items_carry_review_status_and_can_be_filtered(db_session, quarantined):
    token, created, pending_id, _ = quarantined
    held = _insert_quarantine_attempt(db_session, created, evidence_claims=None)
    accepted = _insert_quarantine_attempt(db_session, created, evidence_claims=None)
    _hold(token, held.id)
    _accept(token, accepted.id)

    def ids_for(status=None):
        params = {"review_status": status} if status else {}
        response = client.get("/doctor/review-queue", params=params, headers=_auth_header(token))
        assert response.status_code == 200
        return {item["id"]: item["review_status"] for item in response.json()["items"]}

    assert ids_for() == {pending_id: "PENDING", held.id: "ON_HOLD", accepted.id: "ACCEPTED"}
    assert ids_for("PENDING") == {pending_id: "PENDING"}
    assert ids_for("ON_HOLD") == {held.id: "ON_HOLD"}
    assert ids_for("ACCEPTED") == {accepted.id: "ACCEPTED"}
    assert ids_for("REJECTED") == {}


def test_list_rejects_an_unknown_review_status_filter(db_session, quarantined):
    token, _, _, _ = quarantined
    response = client.get("/doctor/review-queue", params={"review_status": "DONE"}, headers=_auth_header(token))
    assert response.status_code == 422


def test_detail_shows_the_review_decision(db_session, quarantined):
    token, _, attempt_id, _ = quarantined
    _hold(token, attempt_id, reason="보류 사유")
    _reject(token, attempt_id, reason="기각 사유")

    body = client.get(f"/doctor/review-queue/{attempt_id}", headers=_auth_header(token)).json()

    assert body["review_status"] == "REJECTED"
    assert body["review_note"] == "기각 사유"
    assert body["hold_reason"] == "보류 사유"
    assert body["reviewed_by"] == _doctor_id(db_session)
    assert body["reviewed_by_name"]
    assert body["review_updated_at"]


# ============================== DB 제약 ==========================================


def _bare_attempt(db_session, created, **overrides) -> NarrativeGenerationAttempt:
    report = db_session.query(ClinicalReport).filter_by(id=created["id"]).one()
    fields = dict(
        report_id=report.id,
        patient_id=report.patient_id,
        requested_by_user_id=report.created_by_user_id,
        provider="LLM",
        provider_model="m",
        provider_version="1",
        verdict="QUARANTINE",
        reason_codes=[],
        narrative_sha256="c" * 64,
        candidate_text="x",
        created_at=datetime.now(timezone.utc),
    )
    fields.update(overrides)
    return NarrativeGenerationAttempt(**fields)


@pytest.mark.parametrize(
    "overrides",
    [
        {"review_status": "DONE"},
        {"verdict": "BLOCK", "candidate_text": None, "review_status": "ACCEPTED", "review_updated_at": datetime.now(timezone.utc)},
        {"review_status": "ACCEPTED", "review_updated_at": None},
        {"review_status": "PENDING", "review_updated_at": datetime.now(timezone.utc)},
    ],
    ids=["unknown_status", "decided_non_quarantine", "decided_without_time", "pending_with_time"],
)
def test_review_status_constraints(db_session, quarantined, overrides):
    _, created, _, _ = quarantined
    db_session.add(_bare_attempt(db_session, created, **overrides))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


# ===================== 버그 수정: 결정 응답의 결정자 이름 =====================


@pytest.mark.parametrize("action", ["accept", "reject", "hold"])
def test_decision_response_carries_the_reviewer_name(db_session, quarantined, action):
    """결정 직후 화면이 상세를 다시 조회하지 않고도 '결정한 의사'를
    보여줄 수 있도록 응답에 이름을 담는다."""
    token, _, attempt_id, _ = quarantined
    body = {"accept": {}, "reject": {"reason": "근거 불충분"}, "hold": {"reason": "확인 필요"}}[action]

    response = _decide(token, attempt_id, action, body)

    assert response.status_code == 200
    doctor = db_session.query(User).filter_by(email=ENDOCRINE_DOCTOR_EMAIL).one()
    assert response.json()["reviewed_by_name"] == doctor.full_name
