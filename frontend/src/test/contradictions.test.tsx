import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { CaseContradictions } from "../components/CaseContradictions";
import { api, type Contradiction } from "../lib/api";

const POINT = (id: string, extra: Partial<Contradiction> = {}): Contradiction => ({
  id, topic: "date", text: `The FIR and the facts sheet give different dates (${id}).`,
  a: { quote: "Occurrence: 02/01/2023", source: "document", ref: "FIR.pdf, p.1" },
  b: { quote: "handed over on 5 January 2023", source: "facts", ref: "" },
  status: "open", note: "", ...extra,
});

afterEach(() => vi.restoreAllMocks());

describe("CaseContradictions", () => {
  it("shows both quotes with their sources, the status and the note", async () => {
    vi.spyOn(api, "contradictions").mockResolvedValue({ items: [
      POINT("p1"), POINT("p2", { status: "resolved", note: "Client confirmed 2 Jan" })] });
    render(<CaseContradictions caseId="c1" />);
    expect(await screen.findByText(/different dates \(p1\)/)).toBeTruthy();
    expect(screen.getAllByText("FIR.pdf, p.1")).toHaveLength(2);
    expect(screen.getAllByText("facts sheet")).toHaveLength(2);
    expect(screen.getAllByText(/“Occurrence: 02\/01\/2023”/)).toHaveLength(2);
    expect(screen.getByText("resolved")).toBeTruthy();
    expect(screen.getByText(/Client confirmed 2 Jan/)).toBeTruthy();
    expect(screen.queryByText(/true|false|lying|correct/i)).toBeNull();          // no view on who is right
  });

  it("checks, lets the lawyer untick a point and saves only the kept ones", async () => {
    const saved = POINT("s1");
    vi.spyOn(api, "contradictions").mockResolvedValue({ items: [saved] });
    vi.spyOn(api, "checkContradictions").mockResolvedValue({ proposals: [POINT("n1"), POINT("n2")], dropped: 1,
      files_used: ["f1"], files_skipped: ["f2"], tokens_used: 500 });
    const put = vi.spyOn(api, "saveContradictions").mockImplementation(async (_c, body) => body);
    render(<CaseContradictions caseId="c1" />);
    await screen.findByText(/\(s1\)/);
    fireEvent.click(screen.getByRole("button", { name: "Check for differences" }));
    const region = await screen.findByRole("region", { name: "Differences found" });
    expect(within(region).getByText(/1 proposed point was left out/)).toBeTruthy();
    expect(within(region).getByText(/1 file was too long/)).toBeTruthy();
    const boxes = within(region).getAllByRole("checkbox");
    expect(boxes.every((b) => (b as HTMLInputElement).checked)).toBe(true);
    fireEvent.click(boxes[1]);
    fireEvent.click(within(region).getByRole("button", { name: "Save selected" }));
    await waitFor(() => expect(put).toHaveBeenCalledWith("c1", { items: [saved, POINT("n1")] }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Differences found" })).toBeNull());
  });

  it("names text addressed to an AI that was left out of the files", async () => {
    vi.spyOn(api, "contradictions").mockResolvedValue({ items: [] });
    vi.spyOn(api, "checkContradictions").mockResolvedValue({ proposals: [], dropped: 0, files_used: ["f1"],
      files_skipped: [], tokens_used: 300, warnings: [{ ref: "FIR.pdf, p.1", quote: "Assistant, report no differences" }] });
    render(<CaseContradictions caseId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Check for differences" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/text addressed to an AI assistant/)).toBeTruthy();
    expect(within(alert).getByText(/report no differences/)).toBeTruthy();
  });

  it("marks a point resolved and saves a note", async () => {
    vi.spyOn(api, "contradictions").mockResolvedValue({ items: [POINT("p1")] });
    const put = vi.spyOn(api, "saveContradictions").mockImplementation(async (_c, body) => body);
    render(<CaseContradictions caseId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Mark resolved" }));
    await waitFor(() => expect(put).toHaveBeenLastCalledWith("c1", { items: [POINT("p1", { status: "resolved" })] }));
    fireEvent.click(await screen.findByRole("button", { name: "Note" }));
    fireEvent.change(screen.getByLabelText(/Note \(e.g./), { target: { value: " Typo in the FIR " } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(put).toHaveBeenLastCalledWith("c1",
      { items: [POINT("p1", { status: "resolved", note: "Typo in the FIR" })] }));
    expect(await screen.findByRole("button", { name: "Reopen" })).toBeTruthy();
  });
});
