import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../api/client";
import { listReviewQueue, ReviewQueueListResponse, ReviewStatus } from "../api/reviewQueue";
import { formatDateTime } from "../components/labTrend/LabTrendPresentation";
import EvidenceGradeBadge from "../components/reviewQueue/EvidenceGradeBadge";
import ReviewStatusBadge from "../components/reviewQueue/ReviewStatusBadge";
import {
  DECISIONS_NEVER_EDIT_REPORTS,
  EVIDENCE_GRADE_DISCLAIMER,
  formatEncounter,
  reasonLabel,
} from "../components/reviewQueue/reviewQueueLabels";
import FormField from "../components/ui/FormField";
import AppShell from "../components/ui/AppShell";
import AppHeader from "../components/ui/AppHeader";
import Navigation from "../components/ui/Navigation";
import PageHeader from "../components/ui/PageHeader";
import Button from "../components/ui/Button";
import DataTable from "../components/ui/DataTable";
import LinkButton from "../components/ui/LinkButton";
import LoadingState from "../components/ui/LoadingState";
import EmptyState from "../components/ui/EmptyState";
import ErrorState from "../components/ui/ErrorState";
import AlertBox from "../components/ui/AlertBox";
import Card from "../components/ui/Card";

type LoadState = "loading" | "success" | "forbidden" | "error";

type StatusFilter = "" | ReviewStatus;

const PAGE_SIZE = 20;

// V2-3/V2-4: AI 검토함 목록. 자동 검증에서 격리(QUARANTINE)된 AI 설명문과
// 그 검토 상태를 보여준다. 결정(채택/기각/보류)은 상세 화면에서만 한다.
export default function ReviewQueuePage() {
  const { role, logout } = useAuth();
  const navigate = useNavigate();

  function handleLogout() {
    logout();
    navigate("/login");
  }

  const [statusFilter, setStatusFilter] = useState<StatusFilter>("");
  const [page, setPage] = useState(1);
  const [state, setState] = useState<LoadState>("loading");
  const [data, setData] = useState<ReviewQueueListResponse | null>(null);

  async function load() {
    setState("loading");
    try {
      setData(
        await listReviewQueue({
          review_status: statusFilter || undefined,
          page,
          page_size: PAGE_SIZE,
        })
      );
      setState("success");
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401) return; // client.ts가 전역 로그아웃 처리
        if (err.status === 403) {
          setState("forbidden");
          return;
        }
      }
      setState("error");
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter, page]);

  const hasNextPage = data ? data.page * data.page_size < data.total : false;
  const hasPrevPage = data ? data.page > 1 : false;

  return (
    <AppShell
      header={
        <AppHeader brand="EMR 프로토타입">
          <Navigation role={role!} onLogout={handleLogout} />
        </AppHeader>
      }
    >
      <PageHeader
        title="AI 검토함"
        description="자동 검증에서 격리된 AI 설명문 생성 결과입니다. 격리 사유를 확인하고 상세 화면에서 채택·기각·보류를 결정합니다."
      />

      <AlertBox variant="info">
        이 목록의 AI 생성 원문은 진료 보고서에 반영되지 않았으며 환자에게 공개되지 않습니다.{" "}
        {DECISIONS_NEVER_EDIT_REPORTS} {EVIDENCE_GRADE_DISCLAIMER}
      </AlertBox>

      <Card className="filter-toolbar">
        <FormField label="검토 상태" htmlFor="review-status-filter">
          <select
            id="review-status-filter"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as StatusFilter);
              setPage(1);
            }}
          >
            <option value="">전체</option>
            <option value="PENDING">대기 (Pending)</option>
            <option value="ACCEPTED">채택 (Accepted)</option>
            <option value="REJECTED">기각 (Rejected)</option>
            <option value="ON_HOLD">보류 (On Hold)</option>
          </select>
        </FormField>
      </Card>

      {state === "loading" && <LoadingState label="AI 검토함을 불러오는 중..." />}

      {state === "forbidden" && (
        <AlertBox variant="error" role="alert">
          AI 검토함을 조회할 권한이 없습니다.
        </AlertBox>
      )}

      {state === "error" && (
        <ErrorState
          title="AI 검토함을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."
          onRetry={load}
        />
      )}

      {state === "success" && data && data.items.length === 0 && (
        <EmptyState
          title={statusFilter ? "조건에 맞는 검토 항목이 없습니다." : "검토할 격리 항목이 없습니다."}
        />
      )}

      {state === "success" && data && data.items.length > 0 && (
        <Card className="table-card">
          <DataTable label="AI 검토함 목록">
            <table>
              <thead>
                <tr>
                  <th scope="col">생성 시각</th>
                  <th scope="col">환자</th>
                  <th scope="col">Encounter</th>
                  <th scope="col">Provider</th>
                  <th scope="col">격리 사유</th>
                  <th scope="col">근거 정합성</th>
                  <th scope="col">검토 상태</th>
                  <th scope="col" className="cell-action">상세</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((item) => (
                  <tr key={item.id}>
                    <td className="cell-nowrap">{formatDateTime(item.created_at)}</td>
                    <td className="cell-primary">{`${item.patient_name} (${item.patient_mrn})`}</td>
                    <td className="cell-muted cell-nowrap">
                      {formatEncounter(item.encounter_id, item.encounter_date)}
                    </td>
                    <td className="cell-muted">{`${item.provider} · ${item.provider_model}`}</td>
                    <td>
                      <ul className="review-reason-list">
                        {item.reason_codes.map((code) => (
                          <li key={code}>{reasonLabel(code)}</li>
                        ))}
                      </ul>
                    </td>
                    <td>
                      <EvidenceGradeBadge grade={item.evidence_grade} />
                    </td>
                    <td>
                      <ReviewStatusBadge status={item.review_status} />
                    </td>
                    <td className="cell-action">
                      <LinkButton to={`/doctor/review-queue/${item.id}`} variant="ghost">
                        보기
                      </LinkButton>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </DataTable>

          <nav className="pagination" aria-label="페이지 이동">
            <Button
              variant="secondary"
              onClick={() => setPage((p) => p - 1)}
              disabled={!hasPrevPage}
            >
              이전
            </Button>
            <span className="pagination__status">페이지 {data.page}</span>
            <Button
              variant="secondary"
              onClick={() => setPage((p) => p + 1)}
              disabled={!hasNextPage}
            >
              다음
            </Button>
          </nav>
        </Card>
      )}
    </AppShell>
  );
}
