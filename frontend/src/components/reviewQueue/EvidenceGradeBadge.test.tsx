import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import EvidenceGradeBadge from "./EvidenceGradeBadge";

describe("EvidenceGradeBadge", () => {
  it.each([
    ["FULL_MATCH", "근거 전체 일치", "full"],
    ["PARTIAL_MATCH", "근거 일부 일치", "partial"],
    ["NO_MATCH", "근거 불일치", "none"],
  ])("renders %s with its label and modifier", (grade, label, modifier) => {
    render(<EvidenceGradeBadge grade={grade} />);
    const badge = screen.getByText(label);
    expect(badge).toHaveClass("ui-status-badge", `ui-status-badge--evidence-${modifier}`);
    expect(badge).toHaveAttribute("title", grade);
  });

  it("renders an ungraded state when the grade is null", () => {
    render(<EvidenceGradeBadge grade={null} />);
    expect(screen.getByText("판정 불가")).toHaveClass("ui-status-badge--evidence-unknown");
  });

  it("falls back to the ungraded state for an unknown grade", () => {
    render(<EvidenceGradeBadge grade="SOMETHING_NEW" />);
    expect(screen.getByText("판정 불가")).toBeInTheDocument();
  });
});
