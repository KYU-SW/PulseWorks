"""V2-1: 검증 사유(reason) -> 판정(PASS/BLOCK/QUARANTINE) 분류 테스트.

분류는 fail-closed다 - QUARANTINE은 "의사가 문장을 고쳐 해결할 수 있는
표현 문제"로 명시된 사유만으로 이뤄진 경우에만 나오고, 매핑표에 없는
사유나 수치·근거 불일치가 하나라도 섞이면 BLOCK이다. feature flag가
꺼져 있으면 QUARANTINE은 존재하지 않는다(BLOCK으로 처리 - V1 동작).
"""

import pytest

from app.models import NarrativeVerdict
from app.services.narrative_verdict import (
    BLOCK_REASONS,
    QUARANTINE_REASONS,
    classify_verdict,
)

ALL_V1_REASONS = {
    "empty_narrative",
    "narrative_too_long",
    "no_evidence_provided",
    "cited_id_not_in_snapshot",
    "measurement_not_in_snapshot",
    "banned_phrase_detected",
    "evidence_tag_leaked_into_narrative",
}


def test_verdict_has_exactly_three_values():
    assert {v.value for v in NarrativeVerdict} == {"PASS", "BLOCK", "QUARANTINE"}


def test_every_v1_reason_is_mapped_exactly_once():
    assert BLOCK_REASONS | QUARANTINE_REASONS == ALL_V1_REASONS
    assert BLOCK_REASONS & QUARANTINE_REASONS == set()


def test_quarantine_reasons_are_only_the_fixable_wording_problems():
    assert QUARANTINE_REASONS == {"banned_phrase_detected", "evidence_tag_leaked_into_narrative"}


def test_no_reasons_is_pass_regardless_of_flag():
    assert classify_verdict((), quarantine_enabled=False) is NarrativeVerdict.PASS
    assert classify_verdict((), quarantine_enabled=True) is NarrativeVerdict.PASS


@pytest.mark.parametrize("reason", sorted(BLOCK_REASONS))
def test_block_reasons_are_block_even_when_quarantine_enabled(reason):
    assert classify_verdict((reason,), quarantine_enabled=True) is NarrativeVerdict.BLOCK


@pytest.mark.parametrize("reason", sorted(QUARANTINE_REASONS))
def test_quarantine_reasons_are_quarantine_when_enabled(reason):
    assert classify_verdict((reason,), quarantine_enabled=True) is NarrativeVerdict.QUARANTINE


@pytest.mark.parametrize("reason", sorted(QUARANTINE_REASONS))
def test_quarantine_reasons_fall_back_to_block_when_flag_is_off(reason):
    assert classify_verdict((reason,), quarantine_enabled=False) is NarrativeVerdict.BLOCK


def test_mixed_block_and_quarantine_reasons_are_block():
    reasons = ("measurement_not_in_snapshot", "banned_phrase_detected")
    assert classify_verdict(reasons, quarantine_enabled=True) is NarrativeVerdict.BLOCK


def test_unknown_reason_fails_closed_to_block():
    assert classify_verdict(("some_future_reason",), quarantine_enabled=True) is NarrativeVerdict.BLOCK


def test_unknown_reason_mixed_with_quarantine_reason_is_block():
    reasons = ("banned_phrase_detected", "some_future_reason")
    assert classify_verdict(reasons, quarantine_enabled=True) is NarrativeVerdict.BLOCK
