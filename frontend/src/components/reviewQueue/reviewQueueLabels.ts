// V2-3 AI 검토함 라벨. 격리 사유 코드는 backend의
// app/services/narrative_verdict.py QUARANTINE_REASONS와 같은 값이다.
// 모르는 코드는 숨기지 않고 코드 그대로 보여준다.

const REASON_LABELS: Record<string, string> = {
  banned_phrase_detected: "판단·권고성 금지 표현 포함",
  evidence_tag_leaked_into_narrative: "근거 태그가 본문에 노출됨",
};

export function reasonLabel(code: string): string {
  return REASON_LABELS[code] ?? code;
}

export function formatEncounter(encounterId: number | null, encounterDate: string | null): string {
  if (encounterId === null) return "-";
  return encounterDate ? `#${encounterId} · ${encounterDate}` : `#${encounterId}`;
}

// V2-4: 검토 결정별 안내 문구. 채택도 진료 보고서를 바꾸지 않는다.
export const REVIEW_STATUS_MESSAGES: Record<string, string> = {
  ACCEPTED: "AI 제안을 채택했지만 Clinical Report는 변경되지 않았습니다.",
  ON_HOLD: "추가 검토 필요",
  REJECTED: "AI 제안 기각",
};

export const DECISIONS_NEVER_EDIT_REPORTS =
  "채택해도 진료 보고서는 변경되지 않습니다. 보고서 내용은 진료 보고서 화면에서 의사가 직접 수정합니다.";

export const EVIDENCE_GRADE_DISCLAIMER =
  "근거 정합성은 AI가 인용한 근거를 보고서 Snapshot과 대조한 결과이며, 의학적 타당성 판단이 아닙니다.";
