import { render, screen } from "@testing-library/react";
import { SourcesPanel } from "../components/AnswerView";
import type { QueryResponse, SourceDetail } from "../lib/api";

const NI = "Negotiable Instruments Act, 1881 — Section 138";
const UP = "Uttar Pradesh Regulation of Urban Premises Tenancy Act, 2021 — Section 8 [UP only]";

const card = (over: Partial<SourceDetail>): SourceDetail => ({
  label: NI, kind: "provision", act: "Negotiable Instruments Act, 1881", section: "138",
  title: "Dishonour of cheque for insufficiency, etc., of funds in the account", jurisdiction: "IN",
  repealed_by: "", repealed_from: "", notes: [], excerpt: "Where any cheque drawn by a person ...",
  version: "India Code print", ...over,
});

const result = (sources: string[], details?: SourceDetail[]) => ({
  sources, source_details: details, source_status: {}, case_law: [], case_documents: [],
}) as unknown as QueryResponse;

describe("Sources panel citation cards", () => {
  it("shows the Act, section, title, opening words and where the text is from", () => {
    render(<SourcesPanel result={result([NI], [card({})])} />);
    expect(screen.getByText("Negotiable Instruments Act, 1881 — Section 138")).toBeTruthy();
    expect(screen.getByText("Dishonour of cheque for insufficiency, etc., of funds in the account")).toBeTruthy();
    expect(screen.getByText("Where any cheque drawn by a person ...")).toBeTruthy();
    expect(screen.getByText("Text from: India Code print")).toBeTruthy();
    expect(screen.queryByRole("note")).toBeNull();          // nothing claimed about the status
  });

  it("shows a court's note, the state and a repeal", () => {
    const up = card({ label: UP, act: "Uttar Pradesh Regulation of Urban Premises Tenancy Act, 2021", section: "8",
      title: "Rent payable", jurisdiction: "IN-UP", notes: ["Allahabad High Court ... declared ultra vires."] });
    const ipc = card({ label: "Indian Penal Code, 1860 — Section 420", kind: "old_ipc", act: "Indian Penal Code, 1860",
      section: "420", title: "", repealed_by: "Bharatiya Nyaya Sanhita, 2023", repealed_from: "2024-07-01" });
    render(<SourcesPanel result={result([UP, ipc.label], [up, ipc])} />);
    expect(screen.getByRole("note").textContent).toBe("Allahabad High Court ... declared ultra vires.");
    expect(screen.getByText("UP only")).toBeTruthy();
    expect(screen.getByText("Repealed from 2024-07-01; replaced by Bharatiya Nyaya Sanhita, 2023")).toBeTruthy();
    expect(screen.getByText("Old IPC section, with its BNS counterpart")).toBeTruthy();
  });

  it("keeps a plain line for a source without a card", () => {
    render(<SourcesPanel result={result(["No matching provision in the library"])} />);
    expect(screen.getByText("No matching provision in the library")).toBeTruthy();
  });

  it("names a Constitution article as it is stored", () => {
    render(<SourcesPanel result={result(["Constitution of India — Article 21"], [card({
      label: "Constitution of India — Article 21", act: "Constitution of India", section: "Article 21",
      title: "Protection of life and personal liberty" })])} />);
    expect(screen.getByText("Constitution of India — Article 21")).toBeTruthy();
  });
});
