import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { api, type ApprovalRow, type Me, type QueryResponse } from "../lib/api";
import * as auth from "../lib/auth";
import { Review } from "../pages/Review";

const admin: Me = { id: "u1", name: "Asha", email: "a@x.in", role: "admin", firm_id: "f1" };
const row: ApprovalRow = { run_id: "r1", status: "pending", requester_id: "u2", case_id: null, document_type: null,
  created_at: "2026-11-28T09:00:00", decided_at: null, reviewer_id: null };
const detail = {
  session_id: "s", response: "**Summary**\nRetrenchment needs one month's notice.", confidence_score: 0.8,
  legal_domain: "labor", missing_facts: [], uncertainties: [], questions_for_lawyer: [], sources: [], next_steps: [],
  has_document: false, document_hindi: null, document_english: null, is_emergency: false, urgency_level: "",
  human_approval_needed: true, source_status: {}, missing_fields: [], unverified_citations: [], tokens_used: 0,
  run_id: "r1", approval_status: "pending", case_facts: {}, facts_changes: [], facts_status: "", response_time_ms: 0,
} as QueryResponse;

afterEach(() => vi.restoreAllMocks());

it("shows the answer formatted, with an edit toggle for the raw text", async () => {
  vi.spyOn(auth, "useAuth").mockReturnValue({ user: admin, loading: false } as ReturnType<typeof auth.useAuth>);
  vi.spyOn(api, "approvals").mockResolvedValue([row]);
  vi.spyOn(api, "approval").mockResolvedValue(detail);
  render(<MemoryRouter><Review /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: /Answer/ }));
  expect(await screen.findByText("Retrenchment needs one month's notice.")).toBeTruthy();   // rendered, no asterisks
  expect(screen.getByText("Area: Labour")).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: /Answer \(you can edit/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Edit answer" }));
  const box = screen.getByRole("textbox", { name: /Answer \(you can edit/ }) as HTMLTextAreaElement;
  expect(box.value).toContain("**Summary**");
});
