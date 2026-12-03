"""V2-1: validator가 첫 실패에서 멈추지 않고 모든 사유를 모은다.

기존 계약(ok, reason=첫 실패 사유)은 그대로 유지된다 -
tests/test_narrative_validation.py는 수정하지 않는다. 여기서는 새로
추가된 reasons 튜플만 검증한다."""

from app.services.narrative_providers.base import MentionedMeasurement
from app.services.narrative_validation import validate_narrative_provider_result
from tests.test_narrative_validation import _llm_result, _mock_result, _snapshot


def test_a_valid_llm_result_has_no_reasons():
    validation = validate_narrative_provider_result(_llm_result(), _snapshot())
    assert validation.reasons == ()


def test_a_valid_mock_result_has_no_reasons():
    validation = validate_narrative_provider_result(_mock_result(), _snapshot())
    assert validation.reasons == ()


def test_all_failing_checks_are_collected_in_check_order():
    result = _llm_result(
        narrative="HbA1c는 9.9%로 악화되었습니다 [L1].",
        cited_record_ids=["lab_result:999"],
        mentioned_measurements=[MentionedMeasurement("HbA1c", 9.9, "%")],
    )

    validation = validate_narrative_provider_result(result, _snapshot())

    assert validation.ok is False
    assert validation.reasons == (
        "cited_id_not_in_snapshot",
        "measurement_not_in_snapshot",
        "banned_phrase_detected",
        "evidence_tag_leaked_into_narrative",
    )


def test_reason_stays_the_first_collected_reason():
    result = _llm_result(
        narrative="HbA1c는 9.9%로 악화되었습니다.",
        mentioned_measurements=[MentionedMeasurement("HbA1c", 9.9, "%")],
    )

    validation = validate_narrative_provider_result(result, _snapshot())

    assert validation.reason == "measurement_not_in_snapshot"
    assert validation.reasons == ("measurement_not_in_snapshot", "banned_phrase_detected")


def test_wording_only_problems_are_collected_together():
    result = _llm_result(narrative="HbA1c는 8.1%이며 악화되었습니다 (E1).")

    validation = validate_narrative_provider_result(result, _snapshot())

    assert validation.reasons == ("banned_phrase_detected", "evidence_tag_leaked_into_narrative")


def test_empty_narrative_short_circuits_to_a_single_reason():
    # 빈 설명문은 다른 검사를 할 대상 자체가 없다 - V1과 같은 단일 사유.
    validation = validate_narrative_provider_result(_llm_result(narrative="   "), _snapshot())
    assert validation.reasons == ("empty_narrative",)


def test_mock_failure_reasons_are_collected():
    validation = validate_narrative_provider_result(
        _mock_result(cited_record_ids=["lab_result:999"]), _snapshot()
    )
    assert validation.reasons == ("cited_id_not_in_snapshot",)
