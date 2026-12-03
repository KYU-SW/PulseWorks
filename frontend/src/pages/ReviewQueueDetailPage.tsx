import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../api/client";
import { getReviewQueueItem, ReviewDecision, ReviewQueueDetail } from "../api/reviewQueue";
import ReviewDecisionPanel from "../components/reviewQueue/ReviewDecisionPanel";
import { formatDateTime } from "../components/labTrend/LabTrendPresentation";
import EvidenceGradeBadge from "../components/reviewQueue/EvidenceGradeBadge";
import {
  EVIDENCE_GRADE_DISCLAIMER,
  formatEncounter,
  reasonLabel,
} from "../components/reviewQueue/reviewQueueLabels";
import AppShell from "../components/ui/AppShell";
import AppHeader from "../components/ui/AppHeader";
import Navigation from "../components/ui/Navigation";
import PageHeader from "../components/ui/PageHeader";
import SectionCard from "../components/ui/SectionCard";
import LinkButton from "../components/ui/LinkButton";
import AlertBox from "../components/ui/AlertBox";
import LoadingState from "../components/ui/LoadingState";
import ErrorState from "../components/ui/ErrorState";

type LoadState = "loading" | "success" | "forbidden" | "notFound" | "error";

const NOT_FOUND_MESSAGE = "검토 항목을 찾을 수 없거나 조회할 수 없습니다.";

// V2-3: AI 검토함 상세. 격리 사유 → 원문(읽기 전용) → 근거 요약 순서로
// "왜 격리되었는가"를 보여준다.
// V2-4: 하단에 채택/기각/보류 결정 패널을 둔다. 원문을 고치거나 보고서에
// 반영하는 동작은 여전히 없다 - 채택은 의사 표시일 뿐이다.
export default function ReviewQueueDetailPage() {
  const { role, logout } = useAuth();
  const navigate = useNavigate();
  const { attemptId } = useParams();

  function handleLogout() {
    logout();
    navigate("/login");
  }

  const [state, setState] = useState<LoadState>("loading");
  const [item, setItem] = useState<ReviewQueueDetail | null>(null);

  async function load() {
    if (!attemptId || !/^\d+$/.test(attemptId)) {
      setState("notFound");
      return;
    }
    setState("loading");
    try {
      setItem(await getReviewQueueItem(attemptId));
      setState("success");
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401) return;
        if (err.status === 403) {
          setState("forbidden");
          return;
        }
        if (err.status === 404) {
          setState("notFound");
          return;
        }
      }
      setState("error");
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptId]);

  // 결정 응답으로 화면 상태만 갱신한다(상세를 다시 조회하지 않는다).
  function applyDecision(decision: ReviewDecision) {
    setItem((current) =>
      current
        ? {
            ...current,
            review_status: decision.review_status,
            review_updated_at: decision.updated_at,
            reviewed_by: decision.reviewed_by,
            reviewed_by_name: decision.reviewed_by_name,
            review_note: decision.review_note,
            hold_reason: decision.hold_reason,
          }
        : current
    );
  }

  // 409(다른 화면에서 먼저 결정됨): 지금 서버 상태로 다시 불러온다. 실패하면
  // 기존 화면을 그대로 두고, 패널이 이미 보여준 409 안내만 남긴다.
  async function refreshItem() {
    if (!attemptId) return;
    try {
      setItem(await getReviewQueueItem(attemptId));
    } catch {
      // 의도적으로 무시 - 409 안내가 이미 표시되어 있다.
    }
  }

  return (
    <AppShell
      header={
        <AppHeader brand="EMR 프로토타입">
          <Navigation role={role!} onLogout={handleLogout} />
        </AppHeader>
      }
    >
      <PageHeader
        title="AI 검토함 상세"
        description="자동 검증에서 격리된 AI 설명문 생성 결과입니다."
        actions={
          <LinkButton to="/doctor/review-queue" variant="secondary">
            AI 검토함 목록
          </LinkButton>
        }
      />

      {state === "loading" && <LoadingState label="검토 항목을 불러오는 중..." />}

      {state === "forbidden" && (
        <AlertBox variant="error" role="alert">
          AI 검토함을 조회할 권한이 없습니다.
        </AlertBox>
      )}

      {state === "notFound" && <AlertBox variant="error">{NOT_FOUND_MESSAGE}</AlertBox>}

      {state === "error" && (
        <ErrorState
          title="검토 항목을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."
          onRetry={load}
        />
      )}

      {state === "success" && item && (
        <>
          <AlertBox variant="warning" role="alert" title="환자에게 공개되지 않음">
            아래 원문은 자동 검증에서 격리되어 진료 보고서에 반영되지 않았고, 환자 화면에도
            표시되지 않습니다.
          </AlertBox>

          <SectionCard title="격리 요약" className="review-summary">
            <dl className="review-summary__list">
              <div>
                <dt>격리 사유</dt>
                <dd>
                  <ul className="review-reason-list">
                    {item.reason_codes.map((code) => (
                      <li key={code}>{reasonLabel(code)}</li>
                    ))}
                  </ul>
                </dd>
              </div>
              <div>
                <dt>근거 정합성</dt>
                <dd>
                  <EvidenceGradeBadge grade={item.evidence.grade} />
                </dd>
              </div>
              <div>
                <dt>Provider</dt>
                <dd>{`${item.provider} · ${item.provider_model} · v${item.provider_version}`}</dd>
              </div>
              <div>
                <dt>생성 시각</dt>
                <dd>{formatDateTime(item.created_at)}</dd>
              </div>
              <div>
                <dt>환자</dt>
                <dd>{`${item.patient_name} (${item.patient_mrn})`}</dd>
              </div>
              <div>
                <dt>Encounter</dt>
                <dd>{formatEncounter(item.encounter_id, item.encounter_date)}</dd>
              </div>
            </dl>
          </SectionCard>

          <SectionCard title="AI 생성 원문 (읽기 전용)">
            <blockquote className="review-candidate-text">
              {item.candidate_text ?? "저장된 원문이 없습니다."}
            </blockquote>
          </SectionCard>

          <SectionCard title="근거 요약">
            {item.evidence.grade === null ? (
              <p className="page-note">이 생성 시도에는 근거 기록이 저장되어 있지 않습니다.</p>
            ) : (
              <>
                <p className="page-note">{`${item.evidence.total_count}건 중 ${item.evidence.matched_count}건 일치`}</p>
                {item.evidence.items.length > 0 && (
                  <ul className="review-evidence-list">
                    {item.evidence.items.map((evidence, index) => (
                      <li
                        key={`${evidence.kind}-${evidence.reference}-${index}`}
                        className={
                          evidence.matched
                            ? "review-evidence-list__item review-evidence-list__item--matched"
                            : "review-evidence-list__item review-evidence-list__item--unmatched"
                        }
                      >
                        <span>{evidence.label}</span>
                        <span className="review-evidence-list__result">
                          {evidence.matched ? "일치" : "불일치"}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
            <p className="page-note">{EVIDENCE_GRADE_DISCLAIMER}</p>
          </SectionCard>

          <ReviewDecisionPanel item={item} onDecided={applyDecision} onConflict={refreshItem} />
        </>
      )}
    </AppShell>
  );
}
