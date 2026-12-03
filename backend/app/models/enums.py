import enum


class Role(str, enum.Enum):
    DOCTOR = "DOCTOR"
    NURSE = "NURSE"
    ADMIN_STAFF = "ADMIN_STAFF"
    SYSTEM_ADMIN = "SYSTEM_ADMIN"
    PATIENT = "PATIENT"


class Department(str, enum.Enum):
    ENDOCRINOLOGY = "ENDOCRINOLOGY"
    ORTHOPEDICS = "ORTHOPEDICS"
    EMERGENCY_MEDICINE = "EMERGENCY_MEDICINE"


class EncounterType(str, enum.Enum):
    OUTPATIENT = "OUTPATIENT"
    INPATIENT = "INPATIENT"
    EMERGENCY = "EMERGENCY"


class SourceType(str, enum.Enum):
    PATIENT_REPORTED = "PATIENT_REPORTED"
    INSTITUTION_GENERATED = "INSTITUTION_GENERATED"


class AiSummaryStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class SafetyAlertPriority(str, enum.Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class AssignmentRole(str, enum.Enum):
    ATTENDING_PHYSICIAN = "ATTENDING_PHYSICIAN"
    CONSULTING_PHYSICIAN = "CONSULTING_PHYSICIAN"  # 협진 관계
    PRIMARY_NURSE = "PRIMARY_NURSE"


class ClinicalReportType(str, enum.Enum):
    DOCTOR_REFERENCE = "DOCTOR_REFERENCE"
    HANDOFF = "HANDOFF"
    PATIENT_EASY = "PATIENT_EASY"


class ClinicalReportScopeType(str, enum.Enum):
    SINGLE_ENCOUNTER = "SINGLE_ENCOUNTER"
    PERIOD = "PERIOD"
    FULL_HISTORY = "FULL_HISTORY"


# AiSummaryStatus와 값이 같은 이름(DRAFT/APPROVED/REJECTED)이지만 별도
# Enum이다 — ClinicalReport는 AiSummary와 별개의 승인 흐름을 가지므로
# 하나의 Enum 클래스를 두 엔티티가 공유하지 않는다.
class ClinicalReportStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


# V2-1: 설명문 생성 시도 1건에 대한 검증 판정. ClinicalReportStatus와는
# 별개의 축이다 - 보고서 상태(DRAFT/APPROVED/REJECTED)는 의사의 검토
# 결과이고, 이 값은 provider 결과가 자동 검증을 어떻게 통과했는지다.
# DB에는 native Enum이 아니라 String + CHECK로 저장한다
# (app/models/narrative_generation_attempt.py 참고).
class NarrativeVerdict(str, enum.Enum):
    PASS = "PASS"
    BLOCK = "BLOCK"
    QUARANTINE = "QUARANTINE"


# V2-4: QUARANTINE attempt에 대한 의사의 검토 결정. ClinicalReportStatus와
# 무관하다 - ACCEPTED는 "AI 제안을 참고 대상으로 채택한다"는 의사 표시일
# 뿐이고 보고서 내용/상태를 바꾸지 않는다. ACCEPTED/REJECTED는 최종 상태.
class NarrativeReviewStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    ON_HOLD = "ON_HOLD"


# Task F4-A: KR Core IG v1.0.2(STU1)가 공식 Profile로 확인한 7종만 허용한다
# (docs/standards/kr-cdi-kr-core-mapping.md 참고). BMI는 그 7종에 없는
# 계산값이라 별도 VitalType으로 추가하지 않는다 — Backend 공통 서비스가
# 그때그때 계산만 하고 저장하지 않는다(app/services/vital_sign_derived.py).
class VitalType(str, enum.Enum):
    BLOOD_PRESSURE = "BLOOD_PRESSURE"
    BODY_HEIGHT = "BODY_HEIGHT"
    BODY_WEIGHT = "BODY_WEIGHT"
    BODY_TEMPERATURE = "BODY_TEMPERATURE"
    HEART_RATE = "HEART_RATE"
    RESPIRATORY_RATE = "RESPIRATORY_RATE"
    PULSE_OXIMETRY = "PULSE_OXIMETRY"
