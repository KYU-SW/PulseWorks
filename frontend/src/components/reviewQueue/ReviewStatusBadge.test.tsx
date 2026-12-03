import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ReviewStatusBadge from "./ReviewStatusBadge";

describe("ReviewStatusBadge", () => {
  it.each([
    ["PENDING", "검토 대기", "pending"],
    ["ACCEPTED", "채택", "accepted"],
    ["REJECTED", "기각", "rejected"],
    ["ON_HOLD", "보류", "on_hold"],
  ])("renders %s with its label and modifier", (status, label, modifier) => {
    render(<ReviewStatusBadge status={status} />);
    const badge = screen.getByText(label);
    expect(badge).toHaveClass("ui-status-badge", `ui-status-badge--review-${modifier}`);
    expect(badge).toHaveAttribute("title", status);
  });

  it("falls back to an unknown badge for an unexpected status", () => {
    render(<ReviewStatusBadge status="SOMETHING_NEW" />);
    expect(screen.getByText("알 수 없음")).toHaveClass("ui-status-badge--review-unknown");
  });
});
