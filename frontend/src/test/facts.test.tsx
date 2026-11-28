import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { FactsPanel, groupFacts, markEdited, toFacts } from "../components/FactsPanel";
import type { CaseFacts, FactItem } from "../lib/api";

const sheet: CaseFacts = {
  summary: "Worker dismissed without notice.",
  items: [
    { category: "dates", text: "Worked 2 years", source: "user" },
    { category: "parties", text: "Client Ramesh, factory worker", source: "user" },
    { category: "place", text: "Lucknow", source: "lawyer" },
  ],
};

describe("facts helpers", () => {
  it("groups in fixed category order", () => {
    expect(groupFacts(sheet.items).map(([c]) => c)).toEqual(["parties", "dates", "place"]);
  });

  it("marks changed and new items as lawyer-entered, drops empty ones", () => {
    const after: FactItem[] = [
      sheet.items[0],
      { ...sheet.items[1], text: "Client Ramesh Kumar" },
      { category: "other", text: "  ", source: "lawyer" },
      { category: "documents", text: " Appointment letter ", source: "user" },
    ];
    expect(markEdited(sheet.items, after)).toEqual([
      { category: "dates", text: "Worked 2 years", source: "user" },
      { category: "parties", text: "Client Ramesh Kumar", source: "lawyer" },
      { category: "documents", text: "Appointment letter", source: "lawyer" },
    ]);
  });

  it("normalises partial API payloads", () => {
    expect(toFacts(undefined)).toEqual({ summary: "", items: [] });
    expect(toFacts({ items: sheet.items }).summary).toBe("");
  });
});

describe("FactsPanel", () => {
  it("shows facts, changes and who entered them", () => {
    render(<FactsPanel facts={sheet} changes={["Service corrected to 2 years (was 3)"]} />);
    expect(screen.getByText("Worked 2 years")).toBeTruthy();
    expect(screen.getByText("Service corrected to 2 years (was 3)")).toBeTruthy();
    expect(screen.getByText("entered by you")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();   // read-only without onSave
  });

  it("edits and saves the sheet", async () => {
    const onSave = vi.fn(async (_f: CaseFacts) => {});
    render(<FactsPanel facts={sheet} onSave={onSave} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getAllByLabelText("Fact")[0], { target: { value: "Worked 3 years" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[2]);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(onSave.mock.calls[0][0].items).toEqual([
      { category: "dates", text: "Worked 3 years", source: "lawyer" },
      { category: "parties", text: "Client Ramesh, factory worker", source: "user" },
    ]);
    await waitFor(() => expect(screen.getByText("Saved")).toBeTruthy());
  });

  it("warns when the facts could not be updated", () => {
    render(<FactsPanel facts={sheet} status="unavailable" />);
    expect(screen.getByText(/could not be updated/)).toBeTruthy();
  });
});
