import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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

it("shows only the latest clicked row and approves the run that is on screen (no stale reply)", async () => {
  vi.spyOn(auth, "useAuth").mockReturnValue({ user: admin, loading: false } as ReturnType<typeof auth.useAuth>);
  const row2: ApprovalRow = { ...row, run_id: "r2", document_type: "legal_notice" };
  vi.spyOn(api, "approvals").mockResolvedValue([row, row2]);
  let answerFirst: (d: QueryResponse) => void = () => {};
  vi.spyOn(api, "approval").mockImplementation((runId: string) => runId === "r1"
    ? new Promise<QueryResponse>((resolve) => { answerFirst = resolve; })          // slow reply for row A
    : Promise.resolve({ ...detail, run_id: "r2", response: "Notice for row B." }));
  const decide = vi.spyOn(api, "decide").mockResolvedValue(detail);
  render(<MemoryRouter><Review /></MemoryRouter>);
  const list = await screen.findByRole("region", { name: "Pending" });
  await within(list).findAllByRole("button");
  const [a, b] = within(list).getAllByRole("button");
  fireEvent.click(a);
  fireEvent.click(b);
  expect(await screen.findByText("Notice for row B.")).toBeTruthy();
  await act(async () => { answerFirst({ ...detail, response: "Answer for row A." }); });
  expect(screen.queryByText("Answer for row A.")).toBeNull();                     // A's late reply is dropped
  expect(screen.getByText("Notice for row B.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Approve and save to case" }));
  await waitFor(() => expect(decide).toHaveBeenCalledTimes(1));
  expect(decide.mock.calls[0][0]).toBe("r2");
  expect(decide.mock.calls[0][1].edited_response).toBeUndefined();               // B's own text, unchanged
});
