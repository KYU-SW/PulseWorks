import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../auth/AuthContext";
import { setStoredToken } from "../api/client";
import { makeFakeJwt } from "../test/fakeJwt";
import ProtectedRoute from "../routes/ProtectedRoute";
import ReviewQueuePage from "./ReviewQueuePage";

function mockFetchOnce(status: number, body: unknown) {
  return vi.fn().mockResolvedValue({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  });
}

function makeItem(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    id: 7,
    created_at: "2026-11-30T01:02:00Z",
    report_id: 3,
    patient_id: 1,
    patient_name: "합성환자-내분비01",
    patient_mrn: "SYN-0001",
    encounter_id: 10,
    encounter_date: "2026-03-10",
    provider: "LLM",
    provider_model: "qwen3:8b",
    reason_codes: ["banned_phrase_detected"],
    evidence_grade: "FULL_MATCH",
    review_status: "PENDING",
    ...overrides,
  };
}

function listResponse(items: unknown[]) {
  return { items, total: items.length, page: 1, page_size: 20 };
}

function renderPage() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={["/doctor/review-queue"]}>
        <Routes>
          <Route
            path="/doctor/review-queue"
            element={
              <ProtectedRoute allowedRoles={["DOCTOR"]}>
                <ReviewQueuePage />
              </ProtectedRoute>
            }
          />
          <Route path="/doctor/review-queue/:attemptId" element={<div>REVIEW_DETAIL</div>} />
          <Route path="/login" element={<div>LOGIN_SCREEN</div>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );
}

describe("ReviewQueuePage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    sessionStorage.clear();
  });

  it("calls the review queue list API", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    const fetchMock = mockFetchOnce(200, listResponse([makeItem()]));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await screen.findByRole("table");
    expect(String(fetchMock.mock.calls[0][0])).toContain("/doctor/review-queue");
  });

  it("renders a queue row with patient, encounter, provider, reason and grade badge", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal("fetch", mockFetchOnce(200, listResponse([makeItem()])));
    renderPage();

    const table = await screen.findByRole("table");
    const headers = within(table).getAllByRole("columnheader").map((h) => h.textContent);
    expect(headers).toEqual([
      "생성 시각",
      "환자",
      "Encounter",
      "Provider",
      "격리 사유",
      "근거 정합성",
      "검토 상태",
      "상세",
    ]);
    const row = within(table).getAllByRole("row")[1];
    expect(within(row).getByText("합성환자-내분비01 (SYN-0001)")).toBeInTheDocument();
    expect(within(row).getByText("#10 · 2026-03-10")).toBeInTheDocument();
    expect(within(row).getByText("LLM · qwen3:8b")).toBeInTheDocument();
    expect(within(row).getByText("판단·권고성 금지 표현 포함")).toBeInTheDocument();
    expect(within(row).getByText("근거 전체 일치")).toHaveClass("ui-status-badge--evidence-full");
    expect(within(row).getByRole("link", { name: "보기" })).toHaveAttribute(
      "href",
      "/doctor/review-queue/7"
    );
  });

  it("renders PARTIAL_MATCH and NO_MATCH badges", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal(
      "fetch",
      mockFetchOnce(
        200,
        listResponse([
          makeItem({ id: 1, evidence_grade: "PARTIAL_MATCH" }),
          makeItem({ id: 2, evidence_grade: "NO_MATCH" }),
          makeItem({ id: 3, evidence_grade: null }),
        ])
      )
    );
    renderPage();

    expect(await screen.findByText("근거 일부 일치")).toBeInTheDocument();
    expect(screen.getByText("근거 불일치")).toBeInTheDocument();
    expect(screen.getByText("판정 불가")).toBeInTheDocument();
  });

  it("renders a review status badge for every row", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal(
      "fetch",
      mockFetchOnce(
        200,
        listResponse([
          makeItem({ id: 1, review_status: "PENDING" }),
          makeItem({ id: 2, review_status: "ACCEPTED" }),
          makeItem({ id: 3, review_status: "REJECTED" }),
          makeItem({ id: 4, review_status: "ON_HOLD" }),
        ])
      )
    );
    renderPage();

    const table = await screen.findByRole("table");
    expect(within(table).getByText("검토 대기")).toHaveClass("ui-status-badge--review-pending");
    expect(within(table).getByText("채택")).toHaveClass("ui-status-badge--review-accepted");
    expect(within(table).getByText("기각")).toHaveClass("ui-status-badge--review-rejected");
    expect(within(table).getByText("보류")).toHaveClass("ui-status-badge--review-on_hold");
  });

  it("offers a review status filter with all five options", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal("fetch", mockFetchOnce(200, listResponse([makeItem()])));
    renderPage();

    const select = await screen.findByLabelText("검토 상태");
    const options = within(select).getAllByRole("option").map((o) => [
      (o as HTMLOptionElement).value,
      o.textContent,
    ]);
    expect(options).toEqual([
      ["", "전체"],
      ["PENDING", "대기 (Pending)"],
      ["ACCEPTED", "채택 (Accepted)"],
      ["REJECTED", "기각 (Rejected)"],
      ["ON_HOLD", "보류 (On Hold)"],
    ]);
  });

  it("re-queries the API with the chosen review status", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    const fetchMock = mockFetchOnce(200, listResponse([makeItem()]));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    const select = await screen.findByLabelText("검토 상태");
    await userEvent.setup().selectOptions(select, "ON_HOLD");

    await waitFor(() => {
      const lastUrl = String(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0]);
      expect(lastUrl).toContain("review_status=ON_HOLD");
    });
  });

  it("shows a filter-specific empty message", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => listResponse([makeItem()]) })
      .mockResolvedValue({ ok: true, status: 200, json: async () => listResponse([]) });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await userEvent.setup().selectOptions(await screen.findByLabelText("검토 상태"), "REJECTED");

    expect(await screen.findByText("조건에 맞는 검토 항목이 없습니다.")).toBeInTheDocument();
  });

  it("shows an unknown reason code as-is", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal(
      "fetch",
      mockFetchOnce(200, listResponse([makeItem({ reason_codes: ["some_future_reason"] })]))
    );
    renderPage();

    expect(await screen.findByText("some_future_reason")).toBeInTheDocument();
  });

  it("explains the queue is not shown to patients and decisions never edit reports", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal("fetch", mockFetchOnce(200, listResponse([makeItem()])));
    renderPage();

    await screen.findByRole("table");
    expect(screen.getByText(/환자에게 공개되지 않습니다/)).toBeInTheDocument();
    expect(screen.getByText(/채택해도 진료 보고서는 변경되지 않습니다/)).toBeInTheDocument();
    // 결정은 상세 화면에서만 한다 - 목록에는 결정 버튼이 없다.
    expect(screen.queryByRole("button", { name: /채택|기각|보류|승인|반려/ })).not.toBeInTheDocument();
  });

  it("shows an empty state when there is nothing to review", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal("fetch", mockFetchOnce(200, listResponse([])));
    renderPage();

    expect(await screen.findByText("검토할 격리 항목이 없습니다.")).toBeInTheDocument();
  });

  it("shows a permission alert on 403", async () => {
    setStoredToken(makeFakeJwt("DOCTOR"));
    vi.stubGlobal("fetch", mockFetchOnce(403, { detail: "Forbidden for this role" }));
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("AI 검토함을 조회할 권한이 없습니다.");
  });

  it("does not render the page for a PATIENT", async () => {
    setStoredToken(makeFakeJwt("PATIENT"));
    const fetchMock = mockFetchOnce(200, listResponse([makeItem()]));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
