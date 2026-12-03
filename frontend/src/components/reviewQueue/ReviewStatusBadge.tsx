// V2-4: AI 검토함 검토 결정 배지(ui-status-badge 디자인 재사용).

const STATUSES: Record<string, { label: string; modifier: string }> = {
  PENDING: { label: "검토 대기", modifier: "pending" },
  ACCEPTED: { label: "채택", modifier: "accepted" },
  REJECTED: { label: "기각", modifier: "rejected" },
  ON_HOLD: { label: "보류", modifier: "on_hold" },
};

const UNKNOWN = { label: "알 수 없음", modifier: "unknown" };

interface ReviewStatusBadgeProps {
  status: string;
}

export default function ReviewStatusBadge({ status }: ReviewStatusBadgeProps) {
  const known = STATUSES[status];
  const { label, modifier } = known ?? UNKNOWN;

  return (
    <span
      className={`ui-status-badge ui-status-badge--review-${modifier}`}
      title={known ? status : undefined}
    >
      <span className="ui-status-badge__dot" aria-hidden="true" />
      {label}
    </span>
  );
}
