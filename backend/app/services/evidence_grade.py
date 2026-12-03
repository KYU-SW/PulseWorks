"""V2-3: Evidence Match Grade - provider가 인용한 근거가 보고서
Snapshot과 얼마나 맞는지.

이 등급은 의학적 타당성 판정이 아니다. 오직 "AI가 주장한 근거가 저장된
EmrSnapshot에 실제로 있는가"만 본다:
- 인용 기록 ID(cited_record_ids): snapshot.source_record_ids에 있으면 일치
- 언급 수치(검사·활력징후): V1 validator와 같은 대조 규칙
  (narrative_validation의 _measurement_exists_in_snapshot /
  _vital_sign_mentioned_exists_in_snapshot)

등급: 모든 항목 일치 = FULL_MATCH, 일부 일치 = PARTIAL_MATCH,
일치 0건(또는 근거 항목 0건) = NO_MATCH. 근거 기록 자체가 없으면
(evidence_claims=NULL, V2-3 이전 attempt) grade=None - 판정 불가를
NO_MATCH로 꾸며내지 않는다.

순수 함수다 - DB/HTTP를 모르고 snapshot을 수정하지 않는다.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.schemas.clinical_report import EmrSnapshot
from app.services.narrative_providers.base import (
    MentionedMeasurement,
    MentionedVitalSign,
    NarrativeProviderResult,
)
from app.services.narrative_validation import (
    _measurement_exists_in_snapshot,
    _vital_sign_mentioned_exists_in_snapshot,
)


# 화면 표시용 한글 라벨. app/services/narrative_providers/prompt.py의 같은
# 이름 상수와 같은 값이다 - 이 프로젝트는 서비스마다 라벨을 독립적으로
# 선언한다(다른 서비스의 private 상수를 import하지 않는다). 모르는 값은
# 원문을 그대로 쓴다.
_DEPARTMENT_LABELS = {
    "ENDOCRINOLOGY": "내분비내과",
    "ORTHOPEDICS": "정형외과",
    "EMERGENCY_MEDICINE": "응급의학과",
}
_ENCOUNTER_TYPE_LABELS = {
    "OUTPATIENT": "외래",
    "INPATIENT": "입원",
    "EMERGENCY": "응급",
}
_VITAL_TYPE_LABELS = {
    "BLOOD_PRESSURE": "혈압",
    "BODY_HEIGHT": "키",
    "BODY_WEIGHT": "체중",
    "BODY_TEMPERATURE": "체온",
    "HEART_RATE": "맥박",
    "RESPIRATORY_RATE": "호흡수",
    "PULSE_OXIMETRY": "산소포화도",
}
_RECORD_TYPE_LABELS = {
    "encounter": "진료 방문",
    "diagnosis": "진단",
    "lab_result": "검사결과",
    "prescription": "처방",
    "allergy": "알레르기",
    "safety_alert": "안전 알림",
    "clinical_note": "임상 노트",
    "vital_sign": "활력징후",
}


class EvidenceGrade(str, enum.Enum):
    FULL_MATCH = "FULL_MATCH"
    PARTIAL_MATCH = "PARTIAL_MATCH"
    NO_MATCH = "NO_MATCH"


@dataclass(frozen=True)
class EvidenceItem:
    kind: str  # "record" | "lab" | "vital"
    reference: str  # 인용 그대로(기록 ID 또는 "이름 값 단위")
    label: str  # 사람이 읽는 설명 - 일치한 기록이면 Snapshot 내용으로 보강
    matched: bool


@dataclass(frozen=True)
class EvidenceAssessment:
    grade: EvidenceGrade | None
    matched_count: int = 0
    total_count: int = 0
    items: list[EvidenceItem] = field(default_factory=list)


def evidence_claims_from_result(result: NarrativeProviderResult) -> dict:
    """provider 결과의 근거 주장을 JSON 저장용 dict로 옮긴다."""
    return {
        "cited_record_ids": list(result.cited_record_ids),
        "mentioned_measurements": [
            {"test_name": m.test_name, "value": m.value, "unit": m.unit}
            for m in result.mentioned_measurements
        ],
        "mentioned_vital_signs": [
            {
                "vital_type": v.vital_type,
                "value": v.value,
                "value_secondary": v.value_secondary,
                "unit": v.unit,
            }
            for v in result.mentioned_vital_signs
        ],
    }


def assess_evidence(claims: dict | None, snapshot: EmrSnapshot) -> EvidenceAssessment:
    if claims is None:
        return EvidenceAssessment(grade=None)

    source_ids = set(snapshot.source_record_ids)
    items: list[EvidenceItem] = []

    for record_id in claims.get("cited_record_ids", []):
        matched = record_id in source_ids
        label = _record_label(record_id, snapshot) if matched else _missing_record_label(record_id)
        items.append(EvidenceItem("record", record_id, label, matched))

    for m in claims.get("mentioned_measurements", []):
        measurement = MentionedMeasurement(m["test_name"], m["value"], m["unit"])
        reference = f"{measurement.test_name} {_format_number(measurement.value)} {measurement.unit}"
        matched = _measurement_exists_in_snapshot(measurement, snapshot)
        items.append(EvidenceItem("lab", reference, reference, matched))

    for v in claims.get("mentioned_vital_signs", []):
        vital = MentionedVitalSign(v["vital_type"], v["value"], v.get("value_secondary"), v["unit"])
        reference = _vital_reference(vital)
        matched = _vital_sign_mentioned_exists_in_snapshot(vital, snapshot)
        items.append(EvidenceItem("vital", reference, _vital_label(vital), matched))

    matched_count = sum(1 for item in items if item.matched)
    return EvidenceAssessment(
        grade=_grade(matched_count, len(items)),
        matched_count=matched_count,
        total_count=len(items),
        items=items,
    )


def _grade(matched_count: int, total_count: int) -> EvidenceGrade:
    if total_count > 0 and matched_count == total_count:
        return EvidenceGrade.FULL_MATCH
    if matched_count > 0:
        return EvidenceGrade.PARTIAL_MATCH
    return EvidenceGrade.NO_MATCH


def _format_number(value) -> str:
    try:
        return format(Decimal(str(value)).normalize(), "f")
    except InvalidOperation:
        return str(value)


def _vital_value(vital: MentionedVitalSign) -> str:
    value = _format_number(vital.value)
    if vital.value_secondary is not None:
        value = f"{value}/{_format_number(vital.value_secondary)}"
    return value


def _vital_reference(vital: MentionedVitalSign) -> str:
    """인용 원문(reference) - 저장·대조용이라 enum 값을 그대로 둔다."""
    return f"{vital.vital_type} {_vital_value(vital)} {vital.unit}"


def _vital_label(vital: MentionedVitalSign) -> str:
    """화면 표시용 - 활력징후 이름을 한글로 보여준다."""
    name = _VITAL_TYPE_LABELS.get(vital.vital_type, vital.vital_type)
    return f"{name} {_vital_value(vital)} {vital.unit}"


def _encounter_label(encounter) -> str:
    department = _DEPARTMENT_LABELS.get(encounter.department, encounter.department)
    encounter_type = _ENCOUNTER_TYPE_LABELS.get(encounter.encounter_type, encounter.encounter_type)
    return f"{department} {encounter_type} {encounter.start_time.date()}"


def _missing_record_label(record_id: str) -> str:
    """Snapshot에 없는 인용 - 내부 ID 대신 기록 종류만 알려준다."""
    record_type = _RECORD_TYPE_LABELS.get(record_id.partition(":")[0])
    return f"보고서에 없는 {record_type} 기록" if record_type else "보고서에 없는 기록"


def _record_label(record_id: str, snapshot: EmrSnapshot) -> str:
    """일치한 기록 ID를 Snapshot 내용으로 설명한다. 내부 ID(record_id)는
    라벨에 넣지 않는다 - 설명을 만들 수 없으면 기록 종류만 보여준다."""
    record_type, _, raw_id = record_id.partition(":")
    try:
        target_id = int(raw_id)
    except ValueError:
        return _missing_record_label(record_id)

    describe = {
        "encounter": (snapshot.encounters, _encounter_label),
        "diagnosis": (snapshot.diagnoses, lambda d: f"{d.code} {d.description}"),
        "lab_result": (snapshot.lab_results, lambda r: f"{r.test_name} {_format_number(r.value)} {r.unit}"),
        "prescription": (snapshot.prescriptions, lambda p: f"{p.medication_name} {p.dosage}"),
        "allergy": (snapshot.allergies, lambda a: f"알레르기 {a.substance}"),
        "safety_alert": (snapshot.safety_alerts, lambda s: f"안전 알림 {s.rule_id}"),
        "clinical_note": (snapshot.clinical_notes, lambda n: "임상 노트"),
        "vital_sign": (
            snapshot.vital_signs,
            lambda v: _vital_label(
                MentionedVitalSign(v.vital_type, v.value, v.value_secondary, v.unit)
            ),
        ),
    }.get(record_type)
    if describe is None:
        return _missing_record_label(record_id)

    records, to_text = describe
    for record in records:
        if record.id == target_id:
            return to_text(record)
    return _RECORD_TYPE_LABELS[record_type] + " 기록"
