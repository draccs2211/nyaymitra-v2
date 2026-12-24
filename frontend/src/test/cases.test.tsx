import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { api, type CaseDetail as Detail, type CaseRow } from "../lib/api";
import { CaseDetail, caseHistory } from "../pages/CaseDetail";
import { Cases, matchesSearch } from "../pages/Cases";

const detail: Detail = {
  id: "c1", title: "Ramesh v Factory", legal_domain: "labour", status: "active", notes: "Hearing 5 Dec",
  created_at: "2026-11-20T10:00:00", updated_at: "2026-11-28T10:00:00",
  facts: { summary: "Dismissal", items: [{ category: "dates", text: "Worked 2 years", source: "user" }] },
  documents: [{ id: "d1", run_id: "r1", doc_type: "legal_notice", status: "final",
    content_english: "LEGAL NOTICE to ABC Ltd", content_hindi: null, created_at: "2026-11-27T09:00:00" }],
  reviews: [{ run_id: "r1", status: "approved", document_type: "legal_notice",
    created_at: "2026-11-26T09:00:00", decided_at: "2026-11-27T09:00:00" }],
  questions: [{ created_at: "2026-11-26T08:00:00", language: "en", legal_domain: "labour",
    is_emergency: false, query: null }],
  query_text_stored: false,
};

const row = (title: string, extra: Partial<CaseRow> = {}): CaseRow => ({
  id: title, title, legal_domain: "general", status: "active", created_at: "2026-11-20T10:00:00",
  last_activity: "2026-11-28T10:00:00", query_count: 2, document_count: 1, fact_count: 3, ...extra,
});

afterEach(() => vi.restoreAllMocks());

describe("case helpers", () => {
  it("searches titles case-insensitively", () => {
    expect(matchesSearch(row("Ramesh v Factory"), "ramesh")).toBe(true);
    expect(matchesSearch(row("रमेश बनाम फ़ैक्टरी"), "रमेश")).toBe(true);
    expect(matchesSearch(row("Ramesh v Factory"), "deposit")).toBe(false);
    expect(matchesSearch(row("x"), "  ")).toBe(true);
  });

  it("merges questions and reviews newest first", () => {
    expect(caseHistory(detail).map((h) => h.kind)).toEqual(["review", "question"]);
  });
});

describe("Cases list", () => {
  it("lists cases with counts and filters by search", async () => {
    vi.spyOn(api, "cases").mockResolvedValue([row("Ramesh v Factory"), row("Deposit matter")]);
    render(<MemoryRouter><Cases /></MemoryRouter>);
    expect(await screen.findByText("Ramesh v Factory")).toBeTruthy();
    expect(screen.getAllByText("2 questions")).toHaveLength(2);
    expect(screen.getAllByText("1 document")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Search cases"), { target: { value: "deposit" } });
    expect(screen.queryByText("Ramesh v Factory")).toBeNull();
    expect(api.cases).toHaveBeenCalledWith("active");
  });
});

describe("Cases list: busy and errors", () => {
  it("creates one case however often Save is pressed while it is being created", async () => {
    vi.spyOn(api, "cases").mockResolvedValue([]);
    let done: (c: { id: string; title: string }) => void = () => {};
    const create = vi.spyOn(api, "createCase").mockImplementation(
      () => new Promise((resolve) => { done = resolve; }));
    render(<MemoryRouter><Cases /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "+ New case" }));
    fireEvent.change(screen.getByPlaceholderText("Case title"), { target: { value: "Deposit matter" } });
    const form = screen.getByRole("button", { name: "Save" }).closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);                                    // Enter twice before the reply
    expect(create).toHaveBeenCalledTimes(1);
    expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => { done({ id: "c9", title: "Deposit matter" }); });
    expect(create).toHaveBeenCalledTimes(1);
  });

  it("clears the old error when the filter changes", async () => {
    vi.spyOn(api, "cases").mockRejectedValueOnce(new Error("Server busy")).mockResolvedValue([]);
    render(<MemoryRouter><Cases /></MemoryRouter>);
    expect(await screen.findByText("Server busy")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Closed" }));
    await waitFor(() => expect(api.cases).toHaveBeenCalledWith("closed"));
    expect(screen.queryByText("Server busy")).toBeNull();
  });
});

describe("CaseDetail", () => {
  const renderAt = () => render(
    <MemoryRouter initialEntries={["/cases/c1"]}>
      <Routes><Route path="/cases/:id" element={<CaseDetail />} /></Routes>
    </MemoryRouter>,
  );

  it("shows facts, documents and history; question text hidden when not stored", async () => {
    vi.spyOn(api, "caseDetail").mockResolvedValue(detail);
    renderAt();
    expect(await screen.findByDisplayValue("Ramesh v Factory")).toBeTruthy();
    expect(screen.getByText("Worked 2 years")).toBeTruthy();
    expect(screen.getByText("Final (approved)")).toBeTruthy();
    expect(screen.getByText("LEGAL NOTICE to ABC Ltd")).toBeTruthy();   // newest document open
    expect(screen.getByText(/Question text is not stored/)).toBeTruthy();
  });

  it("saves edited details", async () => {
    vi.spyOn(api, "caseDetail").mockResolvedValue(detail);
    const update = vi.spyOn(api, "updateCase").mockResolvedValue(
      { id: "c1", title: "Ramesh v ABC", status: "closed", notes: "Hearing 5 Dec" });
    renderAt();
    fireEvent.change(await screen.findByDisplayValue("Ramesh v Factory"), { target: { value: "Ramesh v ABC" } });
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "closed" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(update).toHaveBeenCalledWith("c1",
      { title: "Ramesh v ABC", notes: "Hearing 5 Dec", status: "closed" }));
    expect(await screen.findByText("Case saved.")).toBeTruthy();
  });
});

describe("CaseDetail downloads", () => {
  it("downloads the open document as Word in the shown language", async () => {
    vi.spyOn(api, "caseDetail").mockResolvedValue(detail);
    const dl = vi.spyOn(api, "downloadDocx").mockResolvedValue({ blob: new Blob(["x"]), filename: "n.docx" });
    const create = vi.fn(() => "blob:1");
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(
      <MemoryRouter initialEntries={["/cases/c1"]}>
        <Routes><Route path="/cases/:id" element={<CaseDetail />} /></Routes>
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Download Word" }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("d1", "en"));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(screen.queryByText(/DRAFT — NOT APPROVED/)).toBeNull();     // final document: no draft note
  });
});

describe("CaseDetail Word download busy", () => {
  it("downloads once while a download is running", async () => {
    vi.spyOn(api, "caseDetail").mockResolvedValue(detail);
    let done: (r: { blob: Blob; filename: string }) => void = () => {};
    const dl = vi.spyOn(api, "downloadDocx").mockImplementation(() => new Promise((resolve) => { done = resolve; }));
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:1"), revokeObjectURL: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(
      <MemoryRouter initialEntries={["/cases/c1"]}>
        <Routes><Route path="/cases/:id" element={<CaseDetail />} /></Routes>
      </MemoryRouter>,
    );
    const button = await screen.findByRole("button", { name: "Download Word" }) as HTMLButtonElement;
    fireEvent.click(button);
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    await act(async () => { done({ blob: new Blob(["x"]), filename: "n.docx" }); });
    expect(dl).toHaveBeenCalledTimes(1);
    expect(button.disabled).toBe(false);
  });
});
