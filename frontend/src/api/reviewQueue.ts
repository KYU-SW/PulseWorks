// backend/app/schemas/review_queue.py의 Pydantic 스키마와 정확히 일치해야
// 하는 타입. V2-3: 목록/상세 GET. V2-4: 채택/기각/보류 결정 POST - 어떤
// 결정도 진료 보고서(ClinicalReport)를 바꾸지 않는다.

import { apiGet, apiPost } from "./client";

export type EvidenceGrade = "FULL_MATCH" | "PARTIAL_MATCH" | "NO_MATCH";

export type ReviewStatus = "PENDING" | "ACCEPTED" | "REJECTED" | "ON_HOLD";

export type ReviewQueueListItem = {
  id: number;
  created_at: string;
  report_id: number;
  patient_id: number;
  patient_name: string;
  patient_mrn: string;
  encounter_id: number | null;
  encounter_date: string | null;
  provider: string;
  provider_model: string;
  reason_codes: string[];
  evidence_grade: string | null;
  review_status: string;
};

export type ReviewQueueListResponse = {
  items: ReviewQueueListItem[];
  total: number;
  page: number;
  page_size: number;
};

export type EvidenceItem = {
  kind: string;
  reference: string;
  label: string;
  matched: boolean;
};

export type EvidenceSummary = {
  grade: string | null;
  matched_count: number;
  total_count: number;
  items: EvidenceItem[];
};

export type ReviewQueueDetail = {
  id: number;
  created_at: string;
  report_id: number;
  patient_id: number;
  patient_name: string;
  patient_mrn: string;
  encounter_id: number | null;
  encounter_date: string | null;
  provider: string;
  provider_model: string;
  provider_version: string;
  reason_codes: string[];
  candidate_text: string | null;
  evidence: EvidenceSummary;
  review_status: string;
  reviewed_by: number | null;
  reviewed_by_name: string | null;
  review_updated_at: string | null;
  review_note: string | null;
  hold_reason: string | null;
};

export type ReviewDecision = {
  id: number;
  review_status: string;
  updated_at: string;
  reviewed_by: number;
  reviewed_by_name: string;
  review_note: string | null;
  hold_reason: string | null;
};

export function listReviewQueue(
  params: { review_status?: ReviewStatus; page?: number; page_size?: number } = {}
): Promise<ReviewQueueListResponse> {
  const query = new URLSearchParams();
  if (params.review_status) query.set("review_status", params.review_status);
  if (params.page !== undefined) query.set("page", String(params.page));
  if (params.page_size !== undefined) query.set("page_size", String(params.page_size));
  const queryString = query.toString();
  return apiGet<ReviewQueueListResponse>(
    queryString ? `/doctor/review-queue?${queryString}` : "/doctor/review-queue"
  );
}

export function getReviewQueueItem(attemptId: string | number): Promise<ReviewQueueDetail> {
  return apiGet<ReviewQueueDetail>(`/doctor/review-queue/${attemptId}`);
}

// 채택은 "AI 제안을 참고 대상으로 채택"한다는 의사 표시일 뿐이다.
export function acceptReviewItem(attemptId: string | number, note?: string): Promise<ReviewDecision> {
  return apiPost<ReviewDecision>(`/doctor/review-queue/${attemptId}/accept`, note ? { note } : {});
}

export function rejectReviewItem(attemptId: string | number, reason: string): Promise<ReviewDecision> {
  return apiPost<ReviewDecision>(`/doctor/review-queue/${attemptId}/reject`, { reason });
}

export function holdReviewItem(attemptId: string | number, reason: string): Promise<ReviewDecision> {
  return apiPost<ReviewDecision>(`/doctor/review-queue/${attemptId}/hold`, { reason });
}
