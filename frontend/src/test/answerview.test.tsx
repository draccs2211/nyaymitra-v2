import { render, screen } from "@testing-library/react";
import { AnswerView } from "../components/AnswerView";
import type { QueryResponse } from "../lib/api";

const base = {
  session_id: "s", response: "**Answer**\nx", confidence_score: 0.8, legal_domain: "general", missing_facts: [],
  uncertainties: [], questions_for_lawyer: [], sources: [], next_steps: [], has_document: false,
  document_hindi: null, document_english: null, is_emergency: true, urgency_level: "CRITICAL",
  human_approval_needed: false, source_status: {}, missing_fields: [], unverified_citations: [], tokens_used: 0,
  approval_status: "not_required", case_facts: {}, facts_changes: [], case_documents: [], case_law: [],
} as unknown as QueryResponse;

describe("AnswerView urgent banner", () => {
  it("is shown for an urgent matter, with the area of law", () => {
    render(<AnswerView result={base} />);
    expect(screen.getByText("Urgent matter (CRITICAL)")).toBeTruthy();
    expect(screen.getByText(/^Area:/)).toBeTruthy();
  });

  it("is not shown above the support reply to someone who may harm themselves", () => {
    const support = { ...base, support_reply: true,
      response: "I'm sorry you are going through this.\n\nPlease talk to someone now:\n- Tele-MANAS: call 14416." };
    render(<AnswerView result={support} />);
    expect(screen.queryByText(/Urgent matter/)).toBeNull();
    expect(screen.queryByText(/^Area:/)).toBeNull();
    expect(screen.getByText(/14416/)).toBeTruthy();
  });
});
