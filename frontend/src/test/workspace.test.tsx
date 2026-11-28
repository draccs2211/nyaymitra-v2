import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { api, type CaseRow, type QueryResponse } from "../lib/api";
import { Workspace } from "../pages/Workspace";

const caseRow: CaseRow = { id: "c1", title: "Ramesh v ABC", legal_domain: "labour", status: "active",
  created_at: "2026-11-20T10:00:00", last_activity: "2026-11-28T10:00:00", query_count: 1, document_count: 0, fact_count: 0 };

const answer = {
  session_id: "s1", response: "**Summary**\nRetrenchment needs notice.", confidence_score: 0.8, legal_domain: "labour",
  missing_facts: ["Date of dismissal"], uncertainties: [], questions_for_lawyer: [], sources: ["IRC 2020 — Section 70"],
  next_steps: [], has_document: false, document_hindi: null, document_english: null, is_emergency: false,
  urgency_level: "", human_approval_needed: false, source_status: {}, missing_fields: [], unverified_citations: [],
  tokens_used: 10, run_id: "r1", approval_status: "not_required", case_facts: { summary: "", items: [] },
  facts_changes: [], facts_status: "unchanged", response_time_ms: 5,
} as QueryResponse;

beforeEach(() => {
  vi.spyOn(api, "cases").mockResolvedValue([caseRow]);
  vi.spyOn(api, "caseFacts").mockResolvedValue({ summary: "", items: [] });
  vi.spyOn(api, "runProgress").mockRejectedValue(new Error("not started"));
});
afterEach(() => vi.restoreAllMocks());

const renderWorkspace = () => render(<MemoryRouter><Workspace /></MemoryRouter>);

describe("Workspace", () => {
  it("fills the question from an example and lists recent cases", async () => {
    renderWorkspace();
    expect(await screen.findByText("Ramesh v ABC", { selector: ".recent .queue-title" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Explain BNS Section 318/ }));
    expect((screen.getByLabelText(/Ask a legal question/) as HTMLTextAreaElement).value)
      .toBe("Explain BNS Section 318 for a cheating complaint.");
  });

  it("asks with Ctrl+Enter, shows the question above the answer, then offers a follow-up", async () => {
    const query = vi.spyOn(api, "query").mockResolvedValue(answer);
    renderWorkspace();
    const box = screen.getByLabelText(/Ask a legal question/);
    fireEvent.change(box, { target: { value: "Fired without notice" } });
    fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(query).toHaveBeenCalledTimes(1));
    expect(query.mock.calls[0][0]).toMatchObject({ query: "Fired without notice", jurisdiction: "IN" });
    expect(await screen.findByText("Your question")).toBeTruthy();
    expect(screen.getByText("Fired without notice")).toBeTruthy();
    expect(screen.getByText("Retrenchment needs notice.")).toBeTruthy();
    expect(screen.getByLabelText("Ask a follow-up")).toBeTruthy();       // conversation continues
    expect(screen.queryByText("What would you like to research?")).toBeNull();
  });

  it("Continue on a recent case selects it", async () => {
    renderWorkspace();
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    await waitFor(() => expect(api.caseFacts).toHaveBeenCalledWith("c1"));
    expect(screen.getByRole("link", { name: /Ramesh v ABC/ })).toBeTruthy();   // case pill in the header
  });
});
