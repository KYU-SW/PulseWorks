"""V2-1: 검증 사유(reason) -> 판정(PASS/BLOCK/QUARANTINE) 분류.

순수 함수다 - DB/HTTP/설정을 모른다. feature flag 값은 호출자(라우터)가
인자로 넘긴다.

분류는 fail-closed다:
- 사유가 없으면 PASS.
- 모든 사유가 QUARANTINE_REASONS(의사가 문장을 고쳐 해결할 수 있는
  표현 문제)에 속하고 flag가 켜져 있을 때만 QUARANTINE.
- 그 밖에는 전부 BLOCK - 수치·근거 불일치(환각 가능성), 매핑표에 없는
  미래의 새 사유, flag가 꺼진 상태의 QUARANTINE 사유(V1 동작) 모두.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.models.enums import NarrativeVerdict

BLOCK_REASONS: frozenset[str] = frozenset(
    {
        "empty_narrative",
        "narrative_too_long",
        "no_evidence_provided",
        "cited_id_not_in_snapshot",
        "measurement_not_in_snapshot",
    }
)

QUARANTINE_REASONS: frozenset[str] = frozenset(
    {
        "banned_phrase_detected",
        "evidence_tag_leaked_into_narrative",
    }
)


def classify_verdict(reasons: Sequence[str], *, quarantine_enabled: bool) -> NarrativeVerdict:
    if not reasons:
        return NarrativeVerdict.PASS
    if quarantine_enabled and all(reason in QUARANTINE_REASONS for reason in reasons):
        return NarrativeVerdict.QUARANTINE
    return NarrativeVerdict.BLOCK
