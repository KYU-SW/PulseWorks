"""V2-3: Evidence Match Grade(FULL_MATCH / PARTIAL_MATCH / NO_MATCH).

의학적 타당성이 아니라 "provider가 인용한 근거가 보고서 Snapshot과
맞는가"만 본다. 인용 기록 ID는 snapshot.source_record_ids에 있어야
일치이고, 수치(검사·활력징후)는 V1 validator와 같은 대조 규칙을 쓴다.
근거 기록 자체가 없으면(V2-3 이전 attempt) 등급은 None(판정 불가)이다
- NO_MATCH로 꾸며내지 않는다."""

import pytest

from app.services.evidence_grade import (
    EvidenceGrade,
    assess_evidence,
    evidence_claims_from_result,
)
from tests.test_narrative_validation import _llm_result, _snapshot, _snapshot_with_vitals
from app.services.narrative_providers.base import MentionedMeasurement, MentionedVitalSign


def _claims(cited=(), measurements=(), vitals=()) -> dict:
    return {
        "cited_record_ids": list(cited),
        "mentioned_measurements": list(measurements),
        "mentioned_vital_signs": list(vitals),
    }


HBA1C_OK = {"test_name": "HbA1c", "value": 8.1, "unit": "%"}
HBA1C_WRONG = {"test_name": "HbA1c", "value": 9.9, "unit": "%"}
BP_OK = {"vital_type": "BLOOD_PRESSURE", "value": 120, "value_secondary": 80, "unit": "mmHg"}
BP_WRONG = {"vital_type": "BLOOD_PRESSURE", "value": 120, "value_secondary": 95, "unit": "mmHg"}


def test_grade_has_exactly_three_values():
    assert {g.value for g in EvidenceGrade} == {"FULL_MATCH", "PARTIAL_MATCH", "NO_MATCH"}


def test_all_cited_ids_and_values_matching_is_full_match():
    assessment = assess_evidence(_claims(["lab_result:1", "encounter:1"], [HBA1C_OK]), _snapshot())
    assert assessment.grade is EvidenceGrade.FULL_MATCH
    assert (assessment.matched_count, assessment.total_count) == (3, 3)


def test_some_cited_ids_missing_is_partial_match():
    assessment = assess_evidence(_claims(["lab_result:1", "lab_result:999"]), _snapshot())
    assert assessment.grade is EvidenceGrade.PARTIAL_MATCH
    assert (assessment.matched_count, assessment.total_count) == (1, 2)


def test_tag_matches_but_value_mismatches_is_partial_match():
    assessment = assess_evidence(_claims(["lab_result:1"], [HBA1C_WRONG]), _snapshot())
    assert assessment.grade is EvidenceGrade.PARTIAL_MATCH


def test_nothing_matching_is_no_match():
    assessment = assess_evidence(_claims(["lab_result:999"], [HBA1C_WRONG]), _snapshot())
    assert assessment.grade is EvidenceGrade.NO_MATCH
    assert (assessment.matched_count, assessment.total_count) == (0, 2)


def test_recorded_but_empty_claims_is_no_match():
    assessment = assess_evidence(_claims(), _snapshot())
    assert assessment.grade is EvidenceGrade.NO_MATCH
    assert assessment.total_count == 0


def test_missing_claims_cannot_be_graded():
    assessment = assess_evidence(None, _snapshot())
    assert assessment.grade is None
    assert assessment.items == []


def test_vital_sign_values_are_compared_including_diastolic():
    full = assess_evidence(_claims(vitals=[BP_OK]), _snapshot_with_vitals())
    wrong = assess_evidence(_claims(vitals=[BP_OK, BP_WRONG]), _snapshot_with_vitals())
    assert full.grade is EvidenceGrade.FULL_MATCH
    assert wrong.grade is EvidenceGrade.PARTIAL_MATCH


def test_items_describe_each_claim_with_a_readable_label_and_match_flag():
    assessment = assess_evidence(
        _claims(["lab_result:1", "lab_result:999"], [HBA1C_WRONG]), _snapshot()
    )
    items = [(i.kind, i.reference, i.matched) for i in assessment.items]
    assert items == [
        ("record", "lab_result:1", True),
        ("record", "lab_result:999", False),
        ("lab", "HbA1c 9.9 %", False),
    ]
    assert "HbA1c" in assessment.items[0].label
    assert assessment.items[1].label == "보고서에 없는 검사결과 기록"


def test_claims_from_provider_result_round_trip_to_the_same_grade():
    result = _llm_result(
        cited_record_ids=["lab_result:1"],
        mentioned_measurements=[MentionedMeasurement("HbA1c", 8.1, "%")],
        mentioned_vital_signs=[MentionedVitalSign("BLOOD_PRESSURE", 120, 80, "mmHg")],
    )
    claims = evidence_claims_from_result(result)

    assert claims == {
        "cited_record_ids": ["lab_result:1"],
        "mentioned_measurements": [HBA1C_OK],
        "mentioned_vital_signs": [BP_OK],
    }
    assert assess_evidence(claims, _snapshot_with_vitals()).grade is EvidenceGrade.FULL_MATCH


# ============ 버그 수정: 근거 라벨에 내부 enum/ID를 노출하지 않는다 ============
# 라벨은 표시용 문자열일 뿐이다 - reference(인용 원문)와 일치 판정·등급은
# 그대로다.


def test_encounter_label_uses_korean_department_and_type_without_internal_id():
    assessment = assess_evidence(_claims(["encounter:1"]), _snapshot())
    assert assessment.items[0].label == "내분비내과 외래 2026-03-10"
    assert assessment.items[0].reference == "encounter:1"


def test_matched_record_labels_never_contain_the_internal_record_id():
    assessment = assess_evidence(_claims(["lab_result:1", "encounter:1"]), _snapshot())
    for item in assessment.items:
        assert item.reference not in item.label
        assert ":" not in item.label


@pytest.mark.parametrize(
    "record_id, label",
    [
        ("lab_result:999", "보고서에 없는 검사결과 기록"),
        ("encounter:999", "보고서에 없는 진료 방문 기록"),
        ("unknown_type:1", "보고서에 없는 기록"),
        ("lab_result:abc", "보고서에 없는 검사결과 기록"),
    ],
)
def test_unmatched_record_label_hides_the_internal_id(record_id, label):
    assessment = assess_evidence(_claims([record_id]), _snapshot())
    assert assessment.items[0].label == label
    assert assessment.items[0].reference == record_id
    assert assessment.items[0].matched is False


def test_vital_labels_use_korean_vital_names_but_keep_the_reference():
    claim = assess_evidence(_claims(vitals=[BP_OK]), _snapshot_with_vitals())
    record = assess_evidence(_claims(["vital_sign:21"]), _snapshot_with_vitals())
    assert claim.items[0].label == "혈압 120/80 mmHg"
    assert claim.items[0].reference == "BLOOD_PRESSURE 120/80 mmHg"
    assert record.items[0].label == "혈압 120/80 mmHg"


def test_unknown_enum_values_fall_back_to_the_raw_value():
    snapshot = _snapshot()
    snapshot.encounters[0].department = "NEW_DEPT"
    assessment = assess_evidence(_claims(["encounter:1"]), snapshot)
    assert assessment.items[0].label == "NEW_DEPT 외래 2026-03-10"


def test_label_changes_do_not_change_the_grade():
    assessment = assess_evidence(_claims(["lab_result:1", "encounter:1"], [HBA1C_OK]), _snapshot())
    assert assessment.grade is EvidenceGrade.FULL_MATCH
    assert (assessment.matched_count, assessment.total_count) == (3, 3)
