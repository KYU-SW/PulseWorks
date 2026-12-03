// StatusBadge와 같은 ui-status-badge 디자인을 그대로 쓰는 근거 정합성
// 배지. 등급이 없거나(근거 미기록) 모르는 값이면 "판정 불가"로 보여준다
// - NO_MATCH로 바꿔 보여주지 않는다.

const GRADES: Record<string, { label: string; modifier: string }> = {
  FULL_MATCH: { label: "근거 전체 일치", modifier: "full" },
  PARTIAL_MATCH: { label: "근거 일부 일치", modifier: "partial" },
  NO_MATCH: { label: "근거 불일치", modifier: "none" },
};

const UNGRADED = { label: "판정 불가", modifier: "unknown" };

interface EvidenceGradeBadgeProps {
  grade: string | null;
}

export default function EvidenceGradeBadge({ grade }: EvidenceGradeBadgeProps) {
  const known = grade !== null ? GRADES[grade] : undefined;
  const { label, modifier } = known ?? UNGRADED;

  return (
    <span
      className={`ui-status-badge ui-status-badge--evidence-${modifier}`}
      title={known && grade ? grade : undefined}
    >
      <span className="ui-status-badge__dot" aria-hidden="true" />
      {label}
    </span>
  );
}
