import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { api, setToken, type CaseFile, type CaseRow, type QueryResponse } from "../lib/api";
import { KEEP_MS, loadWorkspace, saveWorkspace } from "../lib/workspaceStore";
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
  sessionStorage.clear();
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

  it("asks with Enter, shows the question above the answer, then offers a follow-up", async () => {
    const query = vi.spyOn(api, "query").mockResolvedValue(answer);
    renderWorkspace();
    const box = screen.getByLabelText(/Ask a legal question/);
    fireEvent.change(box, { target: { value: "Fired without notice" } });
    fireEvent.keyDown(box, { key: "Enter" });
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

  it("Shift+Enter and an input method's Enter do not send", () => {
    const query = vi.spyOn(api, "query").mockResolvedValue(answer);
    renderWorkspace();
    const box = screen.getByLabelText(/Ask a legal question/);
    fireEvent.change(box, { target: { value: "line one" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    fireEvent.keyDown(box, { key: "Enter", isComposing: true });
    expect(query).not.toHaveBeenCalled();
  });

  it("a case made after the answer gets the chat's facts at once", async () => {
    const facts = { summary: "Daughter's share", items: [{ category: "parties", text: "Client Sita", source: "user" }] };
    vi.spyOn(api, "query").mockResolvedValue({ ...answer, case_facts: facts } as QueryResponse);
    vi.spyOn(api, "createCase").mockResolvedValue({ id: "c2", title: "daughter case" });
    const save = vi.spyOn(api, "saveCaseFacts").mockImplementation(async (_, f) => f);
    renderWorkspace();
    const box = screen.getByLabelText(/Ask a legal question/);
    fireEvent.change(box, { target: { value: "Has she a share?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await screen.findByText("Client Sita");
    fireEvent.click(screen.getByRole("button", { name: "+ New case" }));
    fireEvent.change(screen.getByLabelText("Case title"), { target: { value: "daughter case" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith("c2", facts));
    expect(screen.getByText("Client Sita")).toBeTruthy();
    expect(screen.getByText("Retrenchment needs notice.")).toBeTruthy();       // the conversation stays
  });

  it("switching to another case starts its own conversation and never copies facts", async () => {
    vi.mocked(api.cases).mockResolvedValue([caseRow, { ...caseRow, id: "c2", title: "Other v State" }]);
    vi.mocked(api.caseFacts).mockImplementation(async (id) => (id === "c1"
      ? { summary: "", items: [{ category: "parties", text: "Client Ramesh", source: "user" }] }
      : { summary: "", items: [] }));
    const save = vi.spyOn(api, "saveCaseFacts").mockImplementation(async (_, f) => f);
    renderWorkspace();
    await screen.findByRole("option", { name: "Other v State" });
    const select = screen.getByLabelText("Case");
    fireEvent.change(select, { target: { value: "c1" } });
    await screen.findByText("Client Ramesh");
    fireEvent.change(select, { target: { value: "c2" } });
    await waitFor(() => expect(screen.queryByText("Client Ramesh")).toBeNull());
    await waitFor(() => expect(api.caseFacts).toHaveBeenCalledWith("c2"));
    expect(save).not.toHaveBeenCalled();
  });

  it("attaching a file without a case creates one, and the question waits until the file is read", async () => {
    const row = { id: "f1", case_id: "c2", name: "FIR.pdf", status: "ready", error: null } as CaseFile;
    const create = vi.spyOn(api, "createCase").mockResolvedValue({ id: "c2", title: "New matter" });
    let finish: (f: CaseFile) => void = () => undefined;
    const upload = vi.spyOn(api, "uploadCaseFile").mockReturnValue(new Promise((r) => { finish = r; }));
    const query = vi.spyOn(api, "query").mockResolvedValue(answer);
    renderWorkspace();
    const box = screen.getByLabelText(/Ask a legal question/);
    fireEvent.change(box, { target: { value: "What does the FIR say?" } });
    const file = new File(["x"], "FIR.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByTestId("attach-input"), { target: { files: [file] } });
    await waitFor(() => expect(upload).toHaveBeenCalledWith("c2", file));
    expect(create.mock.calls[0][0]).not.toContain("FIR");            // file names are client information
    fireEvent.keyDown(box, { key: "Enter" });
    expect(query).not.toHaveBeenCalled();
    finish(row);
    expect(await screen.findByText("Ready")).toBeTruthy();
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(query.mock.calls[0][0]).toMatchObject({ case_id: "c2" }));
  });

  it("dropped files are attached to the selected case; a refused one says why", async () => {
    vi.spyOn(api, "uploadCaseFile").mockRejectedValue(new Error("Only PDF, JPG or PNG files"));
    const create = vi.spyOn(api, "createCase");
    renderWorkspace();
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    fireEvent.drop(screen.getByLabelText(/Ask a legal question/), { dataTransfer: { files: [new File(["x"], "a.txt")] } });
    expect(await screen.findByText(/Only PDF, JPG or PNG files/)).toBeTruthy();
    expect(create).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove a.txt" }));
    await waitFor(() => expect(screen.queryByText("a.txt")).toBeNull());
  });

  it("offers a recap when a saved case is opened", async () => {
    const query = vi.spyOn(api, "query").mockResolvedValue(answer);
    renderWorkspace();
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    fireEvent.click(await screen.findByRole("button", { name: "What do we know so far?" }));
    await waitFor(() => expect(query.mock.calls[0][0]).toMatchObject({ query: "What do we know so far?", case_id: "c1" }));
  });

  it("keeps the matter over a page change or refresh, until New matter", async () => {
    const query = vi.spyOn(api, "query").mockResolvedValue(answer);
    vi.spyOn(api, "endSession").mockResolvedValue(null);
    const first = renderWorkspace();
    fireEvent.change(screen.getByLabelText(/Ask a legal question/), { target: { value: "Fired without notice" } });
    fireEvent.click(screen.getByRole("button", { name: /^Ask/ }));
    await screen.findByText("Retrenchment needs notice.");
    first.unmount();
    renderWorkspace();
    expect(screen.getByText("Retrenchment needs notice.")).toBeTruthy();
    const box = screen.getByLabelText("Ask a follow-up");
    fireEvent.change(box, { target: { value: "And gratuity?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(query.mock.calls[1][0]).toMatchObject({ session_id: "s1" }));
    await waitFor(() => expect((screen.getByRole("button", { name: "New matter" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "New matter" }));
    await waitFor(() => expect(loadWorkspace(null).result).toBeNull());
  });
});

describe("workspace store", () => {
  const w = { sessionId: "s1", caseId: "c1", jurisdiction: "IN-UP", query: "", asked: "q", result: answer,
    facts: { summary: "", items: [] } };

  it("keeps the draft beside later answers and saves typed blanks before the next message", async () => {
    const withDraft = { ...answer, has_document: true, approval_status: "pending", run_id: "r9",
      document_english: "NOTICE to [Opposite Party Name]: pay within 15 days.", document_hindi: "सूचना: 15 दिन" } as QueryResponse;
    const small = { ...answer, response: "You're welcome.", sources: [], missing_facts: [], run_id: "r10" } as QueryResponse;
    const query = vi.spyOn(api, "query").mockResolvedValueOnce(withDraft).mockResolvedValueOnce(small);
    const save = vi.spyOn(api, "saveDraft").mockResolvedValue(undefined as never);
    renderWorkspace();
    const box = screen.getByLabelText(/Ask a legal question/);
    fireEvent.change(box, { target: { value: "Draft a notice" } });
    fireEvent.keyDown(box, { key: "Enter" });
    const blank = await screen.findByLabelText("Opposite Party Name");
    expect(screen.getByPlaceholderText(/what to change in the draft/)).toBeTruthy();
    fireEvent.change(blank, { target: { value: "Manoj" } });
    fireEvent.change(screen.getByLabelText("Ask a follow-up"), { target: { value: "ok thanks" } });
    fireEvent.keyDown(screen.getByLabelText("Ask a follow-up"), { key: "Enter" });
    await screen.findByText("You're welcome.");
    expect(save).toHaveBeenCalledWith("r9", expect.objectContaining({ document_english: "NOTICE to Manoj: pay within 15 days." }));
    expect(save.mock.invocationCallOrder[0]).toBeLessThan(query.mock.invocationCallOrder[1]);
    expect(screen.getByText(/pay within 15 days/)).toBeTruthy();          // the draft is still there
    expect(screen.queryByText("Sources")).toBeNull();                     // nothing was searched
  });

  it("a translated answer keeps its missing-facts heading, which has no card", async () => {
    vi.spyOn(api, "query").mockResolvedValue({ ...answer, missing_facts: [], sources: ["This chat"],
      response: "**सारांश**\nहिस्सा माँगा जा सकता है।\n\n**अनुपलब्ध तथ्य**\n- मृत्यु की तारीख" } as QueryResponse);
    renderWorkspace();
    const box = screen.getByLabelText(/Ask a legal question/);
    fireEvent.change(box, { target: { value: "translate your last answer" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("मृत्यु की तारीख")).toBeTruthy();
  });

  it("signing out removes the matter", () => {
    saveWorkspace(w);
    setToken(null);
    expect(loadWorkspace(null)).toEqual({ caseId: "" });
  });

  it("after the server's session has ended only the case is restored", () => {
    saveWorkspace(w, 0);
    expect(loadWorkspace(null, KEEP_MS - 1).asked).toBe("q");
    expect(loadWorkspace(null, KEEP_MS + 1)).toEqual({ caseId: "c1", jurisdiction: "IN-UP" });
  });

  it("a link to another case does not show this matter", () => {
    saveWorkspace(w);
    expect(loadWorkspace("c9")).toEqual({ caseId: "c9" });
    expect(loadWorkspace("c1").asked).toBe("q");
  });
});
