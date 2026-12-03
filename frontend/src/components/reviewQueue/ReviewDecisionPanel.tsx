import { useState } from "react";
import { ApiError } from "../../api/client";
import {
  acceptReviewItem,
  holdReviewItem,
  rejectReviewItem,
  ReviewDecision,
  ReviewQueueDetail,
} from "../../api/reviewQueue";
import { formatDateTime } from "../labTrend/LabTrendPresentation";
import AlertBox from "../ui/AlertBox";
import Button from "../ui/Button";
import FormField from "../ui/FormField";
import LinkButton from "../ui/LinkButton";
import SectionCard from "../ui/SectionCard";
import ReviewStatusBadge from "./ReviewStatusBadge";
import { REVIEW_STATUS_MESSAGES } from "./reviewQueueLabels";

type DecisionMode = "accept" | "reject" | "hold";

// backend의 _ALLOWED_TRANSITIONS와 같은 표. 화면은 편의일 뿐이고 실제
// 전이 검증은 서버가 한다(불가능한 전이는 409).
const ALLOWED_ACTIONS: Record<string, DecisionMode[]> = {
  PENDING: ["accept", "reject", "hold"],
  ON_HOLD: ["accept", "reject"],
};

const ACTION_LABELS: Record<DecisionMode, { button: string; confirm: string; field: string }> = {
  accept: { button: "채택", confirm: "채택 확정", field: "메모 (선택)" },
  reject: { button: "기각", confirm: "기각 확정", field: "기각 사유 (필수)" },
  hold: { button: "보류", confirm: "보류 확정", field: "보류 사유 (필수)" },
};

interface ReviewDecisionPanelProps {
  item: ReviewQueueDetail;
  onDecided: (decision: ReviewDecision) => void;
  // 409일 때 호출 - 상세를 다시 불러와 화면을 서버 상태와 맞춘다.
  onConflict: () => Promise<void>;
}

// V2-4: 채택/기각/보류 결정. 채택은 "AI 제안을 참고 대상으로 채택"한다는
// 의사 표시일 뿐이다 - 이 패널은 진료 보고서 API를 호출하지 않는다.
// 보고서 내용 수정은 "진료 보고서 열기"로 이동해 의사가 직접 한다.
export default function ReviewDecisionPanel({ item, onDecided, onConflict }: ReviewDecisionPanelProps) {
  const [mode, setMode] = useState<DecisionMode | null>(null);
  const [text, setText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const actions = ALLOWED_ACTIONS[item.review_status] ?? [];
  const statusMessage = REVIEW_STATUS_MESSAGES[item.review_status];
  const reasonRequired = mode === "reject" || mode === "hold";
  const canSubmit = !submitting && (!reasonRequired || text.trim() !== "");

  function open(next: DecisionMode) {
    setMode(next);
    setText("");
    setError(null);
  }

  function cancel() {
    setMode(null);
    setText("");
    setError(null);
  }

  async function submit() {
    if (!mode || !canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      const trimmed = text.trim();
      const decision =
        mode === "accept"
          ? await acceptReviewItem(item.id, trimmed || undefined)
          : mode === "reject"
            ? await rejectReviewItem(item.id, trimmed)
            : await holdReviewItem(item.id, trimmed);
      setMode(null);
      setText("");
      onDecided(decision);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      if (err instanceof ApiError && err.status === 403) {
        setError("검토 결정 권한이 없습니다.");
      } else if (err instanceof ApiError && err.status === 409) {
        // 이미 다른 결정이 있다 - 입력 폼을 닫고 현재 상태로 다시 불러온다.
        setMode(null);
        setText("");
        setError(err.message);
        await onConflict();
      } else if (err instanceof ApiError && err.status === 404) {
        setError(err.message);
      } else {
        setError("검토 결정을 저장하지 못했습니다. 잠시 후 다시 시도해 주세요.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <SectionCard title="검토 결정" className="review-decision">
      <dl className="review-summary__list">
        <div>
          <dt>검토 상태</dt>
          <dd>
            <ReviewStatusBadge status={item.review_status} />
          </dd>
        </div>
        {item.review_updated_at && (
          <div>
            <dt>결정 시각</dt>
            <dd>{formatDateTime(item.review_updated_at)}</dd>
          </div>
        )}
        {item.reviewed_by_name && (
          <div>
            <dt>결정한 의사</dt>
            <dd>{item.reviewed_by_name}</dd>
          </div>
        )}
        {item.hold_reason && (
          <div>
            <dt>보류 사유</dt>
            <dd>{item.hold_reason}</dd>
          </div>
        )}
        {item.review_note && (
          <div>
            <dt>{item.review_status === "REJECTED" ? "기각 사유" : "메모"}</dt>
            <dd>{item.review_note}</dd>
          </div>
        )}
      </dl>

      {statusMessage && (
        <div role="status" className="review-decision__status">
          <AlertBox variant={item.review_status === "REJECTED" ? "error" : item.review_status === "ON_HOLD" ? "warning" : "success"}>
            {statusMessage}
          </AlertBox>
        </div>
      )}

      {error && (
        <AlertBox variant="error" role="alert">
          {error}
        </AlertBox>
      )}

      {actions.length > 0 && mode === null && (
        <div className="review-decision__actions">
          {actions.map((action) => (
            <Button
              key={action}
              variant={action === "accept" ? "primary" : action === "reject" ? "danger" : "secondary"}
              onClick={() => open(action)}
            >
              {ACTION_LABELS[action].button}
            </Button>
          ))}
        </div>
      )}

      {mode !== null && (
        <div className="review-decision__form">
          {mode === "accept" && (
            <p className="page-note">
              채택은 의사 표시이며 진료 보고서를 변경하지 않습니다. 보고서 내용은 &quot;진료
              보고서 열기&quot;에서 의사가 직접 수정합니다.
            </p>
          )}
          <FormField label={ACTION_LABELS[mode].field} htmlFor="review-decision-text">
            <textarea
              id="review-decision-text"
              value={text}
              maxLength={2000}
              rows={3}
              onChange={(e) => setText(e.target.value)}
            />
          </FormField>
          <div className="review-decision__actions">
            <Button
              variant={mode === "reject" ? "danger" : "primary"}
              onClick={submit}
              disabled={!canSubmit}
              loading={submitting}
            >
              {ACTION_LABELS[mode].confirm}
            </Button>
            <Button variant="secondary" onClick={cancel} disabled={submitting}>
              취소
            </Button>
          </div>
        </div>
      )}

      <div className="review-decision__links">
        <LinkButton to={`/doctor/reports/${item.report_id}`} variant="ghost">
          진료 보고서 열기
        </LinkButton>
      </div>
    </SectionCard>
  );
}
