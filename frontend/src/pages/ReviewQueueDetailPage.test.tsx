import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../auth/AuthContext";
import { setStoredToken } from "../api/client";
import { makeFakeJwt } from "../test/fakeJwt";
import ProtectedRoute from "../routes/ProtectedRoute";
import ReviewQueueDetailPage from "./ReviewQueueDetailPage";

function mockFetchOnce(status: number, body: unknown) {
  return vi.fn().mockResolvedValue({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  });
}

const CANDIDATE = "HbA1c 7.2%로 상태가 악화되었습니다.";

function makeDetail(overrides: Partial<Record<string, unknown>> = {}) {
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
    provider_version: "1",
    reason_codes: ["banned_phrase_detected", "evidence_tag_leaked_into_narrative"],
    candidate_text: CANDIDATE,
    evidence: {
      grade: "PARTIAL_MATCH",
      matched_count: 1,
      total_count: 2,
      items: [
        { kind: "lab", reference: "HbA1c 7.2 %", label: "HbA1c 7.2 %", matched: true },
        { kind: "record", reference: "lab_result:999", label: "lab_result:999", matched: false },
      ],
    },
    review_status: "PENDING",
    reviewed_by: null,
    reviewed_by_name: null,
    review_updated_at: null,
    review_note: null,
    hold_reason: null,
    ...overrides,
  };
}

function response(status: number, body: unknown) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  };
}

// 첫 호출은 상세 GET, 두 번째 호출은 결정 POST.
function mockDetailThenDecision(decisionStatus: number, decisionBody: unknown, detail = makeDetail()) {
  return vi
    .fn()
    .mockResolvedValueOnce(response(200, detail))
    .mockResolvedValueOnce(response(decisionStatus, decisionBody));
}

function decision(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    id: 7,
    review_status: "ACCEPTED",
    updated_at: "2026-11-30T02:00:00Z",
    reviewed_by: 2,
    reviewed_by_name: "합성의사-내분비01",
    review_note: null,
    hold_reason: null,
    ...overrides,
  };
}

function renderPage(role: "DOCTOR" | "PATIENT" = "DOCTOR") {
  setStoredToken(makeFakeJwt(role));
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={["/doctor/review-queue/7"]}>
        <Routes>
          <Route
            path="/doctor/review-queue/:attemptId"
            element={
              <ProtectedRoute allowedRoles={["DOCTOR"]}>
                <ReviewQueueDetailPage />
              </ProtectedRoute>
            }
          />
          <Route path="/login" element={<div>LOGIN_SCREEN</div>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>
  );
}

describe("ReviewQueueDetailPage", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    sessionStorage.clear();
  });

  it("calls the review queue detail API for the route id", async () => {
    const fetchMock = mockFetchOnce(200, makeDetail());
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await screen.findByText(CANDIDATE);
    expect(String(fetchMock.mock.calls[0][0])).toContain("/doctor/review-queue/7");
  });

  it("always shows the not-disclosed-to-patient warning card", async () => {
    vi.stubGlobal("fetch", mockFetchOnce(200, makeDetail()));
    renderPage();

    const warning = await screen.findByRole("alert");
    expect(warning).toHaveTextContent("환자에게 공개되지 않음");
    expect(warning).toHaveClass("ui-alert--warning");
  });

  it("shows the quarantine reasons, grade, provider and created time at the top", async () => {
    vi.stubGlobal("fetch", mockFetchOnce(200, makeDetail()));
    renderPage();

    const summary = await screen.findByRole("region", { name: "격리 요약" });
    expect(within(summary).getByText("판단·권고성 금지 표현 포함")).toBeInTheDocument();
    expect(within(summary).getByText("근거 태그가 본문에 노출됨")).toBeInTheDocument();
    expect(within(summary).getByText("근거 일부 일치")).toHaveClass("ui-status-badge--evidence-partial");
    expect(within(summary).getByText("LLM · qwen3:8b · v1")).toBeInTheDocument();
    expect(within(summary).getByText("합성환자-내분비01 (SYN-0001)")).toBeInTheDocument();
  });

  it("renders the candidate text read-only", async () => {
    vi.stubGlobal("fetch", mockFetchOnce(200, makeDetail()));
    renderPage();

    const candidate = await screen.findByText(CANDIDATE);
    expect(candidate.closest("textarea, input, [contenteditable='true']")).toBeNull();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("lists each evidence item with its match result", async () => {
    vi.stubGlobal("fetch", mockFetchOnce(200, makeDetail()));
    renderPage();

    const evidence = await screen.findByRole("region", { name: "근거 요약" });
    expect(within(evidence).getByText("2건 중 1건 일치")).toBeInTheDocument();
    const rows = within(evidence).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("HbA1c 7.2 %");
    expect(rows[0]).toHaveTextContent("일치");
    expect(rows[1]).toHaveTextContent("lab_result:999");
    expect(rows[1]).toHaveTextContent("불일치");
    expect(within(evidence).getByText(/의학적 타당성 판단이 아닙니다/)).toBeInTheDocument();
  });

  it("explains when evidence was not recorded", async () => {
    vi.stubGlobal(
      "fetch",
      mockFetchOnce(
        200,
        makeDetail({ evidence: { grade: null, matched_count: 0, total_count: 0, items: [] } })
      )
    );
    renderPage();

    expect(await screen.findByText("판정 불가")).toBeInTheDocument();
    expect(screen.getByText("이 생성 시도에는 근거 기록이 저장되어 있지 않습니다.")).toBeInTheDocument();
  });

  // ============ V2-4 Decision Workflow ============
  // (V2-3의 "결정 버튼 없음" 테스트를 대체한다 - 사양이 결정 버튼 추가로 바뀜.)

  it("renders accept, reject and hold buttons for a PENDING item", async () => {
    vi.stubGlobal("fetch", mockFetchOnce(200, makeDetail()));
    renderPage();

    const decisionCard = await screen.findByRole("region", { name: "검토 결정" });
    expect(within(decisionCard).getByText("검토 대기")).toHaveClass("ui-status-badge--review-pending");
    expect(within(decisionCard).getByRole("button", { name: "채택" })).toBeInTheDocument();
    expect(within(decisionCard).getByRole("button", { name: "기각" })).toBeInTheDocument();
    expect(within(decisionCard).getByRole("button", { name: "보류" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "AI 검토함 목록" })).toHaveAttribute(
      "href",
      "/doctor/review-queue"
    );
    expect(screen.getByRole("link", { name: "진료 보고서 열기" })).toHaveAttribute(
      "href",
      "/doctor/reports/3"
    );
  });

  it("only offers accept and reject for an ON_HOLD item, and shows the hold reason", async () => {
    vi.stubGlobal(
      "fetch",
      mockFetchOnce(
        200,
        makeDetail({
          review_status: "ON_HOLD",
          hold_reason: "담당 교수 확인 필요",
          reviewed_by: 2,
          reviewed_by_name: "내분비 담당의",
          review_updated_at: "2026-11-30T02:00:00Z",
        })
      )
    );
    renderPage();

    const decisionCard = await screen.findByRole("region", { name: "검토 결정" });
    expect(within(decisionCard).getByRole("button", { name: "채택" })).toBeInTheDocument();
    expect(within(decisionCard).getByRole("button", { name: "기각" })).toBeInTheDocument();
    expect(within(decisionCard).queryByRole("button", { name: "보류" })).not.toBeInTheDocument();
    expect(within(decisionCard).getByText("담당 교수 확인 필요")).toBeInTheDocument();
    expect(within(decisionCard).getByRole("status")).toHaveTextContent("추가 검토 필요");
  });

  it.each([
    ["ACCEPTED", "AI 제안을 채택했지만 Clinical Report는 변경되지 않았습니다."],
    ["REJECTED", "AI 제안 기각"],
  ])("shows no decision buttons for a final %s item", async (status, message) => {
    vi.stubGlobal(
      "fetch",
      mockFetchOnce(
        200,
        makeDetail({ review_status: status, reviewed_by: 2, review_updated_at: "2026-11-30T02:00:00Z" })
      )
    );
    renderPage();

    const decisionCard = await screen.findByRole("region", { name: "검토 결정" });
    expect(within(decisionCard).queryByRole("button", { name: /채택|기각|보류/ })).not.toBeInTheDocument();
    expect(within(decisionCard).getByRole("status")).toHaveTextContent(message);
  });

  it("accepts with an optional note and says the clinical report was not changed", async () => {
    const fetchMock = mockDetailThenDecision(200, decision({ review_note: "참고만 함" }));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "채택" }));
    expect(screen.getByText(/채택은 의사 표시이며 진료 보고서를 변경하지 않습니다/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("메모 (선택)"), "참고만 함");
    await user.click(screen.getByRole("button", { name: "채택 확정" }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("AI 제안을 채택했지만 Clinical Report는 변경되지 않았습니다.");
    const [url, init] = fetchMock.mock.calls[1];
    expect(String(url)).toContain("/doctor/review-queue/7/accept");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ note: "참고만 함" });
    expect(screen.getByText("채택", { selector: ".ui-status-badge" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /채택|기각|보류/ })).not.toBeInTheDocument();
  });

  it("requires a reason before a reject can be confirmed", async () => {
    const fetchMock = mockDetailThenDecision(200, decision({ review_status: "REJECTED", review_note: "근거 부족" }));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "기각" }));
    const confirm = screen.getByRole("button", { name: "기각 확정" });
    expect(confirm).toBeDisabled();
    await user.type(screen.getByLabelText("기각 사유 (필수)"), "근거 부족");
    expect(confirm).toBeEnabled();
    await user.click(confirm);

    expect(await screen.findByRole("status")).toHaveTextContent("AI 제안 기각");
    const [url, init] = fetchMock.mock.calls[1];
    expect(String(url)).toContain("/doctor/review-queue/7/reject");
    expect(JSON.parse(init.body)).toEqual({ reason: "근거 부족" });
  });

  it("holds with a reason and shows that more review is needed", async () => {
    const fetchMock = mockDetailThenDecision(
      200,
      decision({ review_status: "ON_HOLD", hold_reason: "교수 확인" })
    );
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "보류" }));
    await user.type(screen.getByLabelText("보류 사유 (필수)"), "교수 확인");
    await user.click(screen.getByRole("button", { name: "보류 확정" }));

    expect(await screen.findByRole("status")).toHaveTextContent("추가 검토 필요");
    expect(String(fetchMock.mock.calls[1][0])).toContain("/doctor/review-queue/7/hold");
    expect(screen.getByText("교수 확인")).toBeInTheDocument();
  });

  it("can cancel a pending decision form without calling the API", async () => {
    const fetchMock = mockFetchOnce(200, makeDetail());
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "기각" }));
    await user.click(screen.getByRole("button", { name: "취소" }));

    expect(screen.queryByLabelText("기각 사유 (필수)")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("explains a 409 and refreshes the item to its current decision", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(response(200, makeDetail()))
      .mockResolvedValueOnce(
        response(409, {
          detail: "이미 검토가 완료된 항목이거나 지금 상태에서 할 수 없는 결정입니다.",
        })
      )
      .mockResolvedValueOnce(
        response(
          200,
          makeDetail({
            review_status: "REJECTED",
            review_updated_at: "2026-11-30T03:00:00Z",
            reviewed_by: 9,
            reviewed_by_name: "합성의사-다른담당",
            review_note: "다른 화면에서 기각",
          })
        )
      );
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "채택" }));
    await user.click(screen.getByRole("button", { name: "채택 확정" }));

    expect(
      await screen.findByText("이미 검토가 완료된 항목이거나 지금 상태에서 할 수 없는 결정입니다.")
    ).toBeInTheDocument();
    expect(await screen.findByText("기각", { selector: ".ui-status-badge" })).toBeInTheDocument();
    expect(screen.queryByText("검토 대기")).not.toBeInTheDocument();
    expect(screen.getByText("합성의사-다른담당")).toBeInTheDocument();
    expect(screen.getByText("다른 화면에서 기각")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "채택 확정" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(채택|기각|보류)$/ })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const [url, init] = fetchMock.mock.calls[2];
    expect(String(url)).toContain("/doctor/review-queue/7");
    expect(init?.method ?? "GET").toBe("GET");
  });

  it("keeps the 409 message when refreshing after the conflict fails", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(response(200, makeDetail()))
      .mockResolvedValueOnce(
        response(409, {
          detail: "이미 검토가 완료된 항목이거나 지금 상태에서 할 수 없는 결정입니다.",
        })
      )
      .mockRejectedValueOnce(new TypeError("network down"));
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "채택" }));
    await user.click(screen.getByRole("button", { name: "채택 확정" }));

    expect(
      await screen.findByText("이미 검토가 완료된 항목이거나 지금 상태에서 할 수 없는 결정입니다.")
    ).toBeInTheDocument();
    expect(screen.getByText("AI 생성 원문 (읽기 전용)")).toBeInTheDocument();
  });

  it("shows who decided right after the decision without reloading", async () => {
    const fetchMock = mockDetailThenDecision(
      200,
      decision({ review_status: "ON_HOLD", hold_reason: "교수 확인", reviewed_by_name: "합성의사-내분비01" })
    );
    vi.stubGlobal("fetch", fetchMock);
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "보류" }));
    await user.type(screen.getByLabelText("보류 사유 (필수)"), "교수 확인");
    await user.click(screen.getByRole("button", { name: "보류 확정" }));

    expect(await screen.findByRole("status")).toHaveTextContent("추가 검토 필요");
    expect(screen.getByText("결정한 의사")).toBeInTheDocument();
    expect(screen.getByText("합성의사-내분비01")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("shows a permission error when the decision is forbidden", async () => {
    vi.stubGlobal("fetch", mockDetailThenDecision(403, { detail: "Forbidden for this role" }));
    renderPage();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "보류" }));
    await user.type(screen.getByLabelText("보류 사유 (필수)"), "x");
    await user.click(screen.getByRole("button", { name: "보류 확정" }));

    expect(await screen.findByText("검토 결정 권한이 없습니다.")).toBeInTheDocument();
    expect(screen.getByText("검토 대기")).toBeInTheDocument();
  });

  it("shows a not-found message on 404", async () => {
    vi.stubGlobal(
      "fetch",
      mockFetchOnce(404, { detail: "검토 항목을 찾을 수 없거나 조회할 수 없습니다." })
    );
    renderPage();

    expect(await screen.findByText("검토 항목을 찾을 수 없거나 조회할 수 없습니다.")).toBeInTheDocument();
    expect(screen.queryByText(CANDIDATE)).not.toBeInTheDocument();
  });

  it("does not load anything for a PATIENT", async () => {
    const fetchMock = mockFetchOnce(200, makeDetail());
    vi.stubGlobal("fetch", fetchMock);
    renderPage("PATIENT");

    expect(screen.queryByText(CANDIDATE)).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
