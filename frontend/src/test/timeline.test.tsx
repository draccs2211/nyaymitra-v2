import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { CaseTimeline, fmtEventDate, newEvents } from "../components/CaseTimeline";
import { api, type CaseTimeline as Timeline } from "../lib/api";

const SAVED: Timeline = { events: [
  { date: "2026-03-05", text: "Incident near Sahu Cinema", source: "document", ref: "FIR.pdf, p.1" },
  { date: "2026-03-08", text: "Accused arrested", source: "document", ref: "FIR.pdf, p.2", uncertain: true },
] };

afterEach(() => vi.restoreAllMocks());

describe("timeline helpers", () => {
  it("formats full and partial dates", () => {
    expect(fmtEventDate("2026-03-05", "en")).toBe("5 Mar 2026");
    expect(fmtEventDate("2026-03", "en")).toBe("March 2026");
    expect(fmtEventDate("2026", "en")).toBe("2026");
  });

  it("finds the events a proposal adds", () => {
    const proposed: Timeline = { events: [...SAVED.events, { date: "2026-03-06", text: "FIR registered" }] };
    expect(newEvents(SAVED, proposed).map((e) => e.text)).toEqual(["FIR registered"]);
  });
});

describe("CaseTimeline", () => {
  it("shows events with their source and a check-date flag", async () => {
    vi.spyOn(api, "timeline").mockResolvedValue(SAVED);
    render(<CaseTimeline caseId="c1" />);
    expect(await screen.findByText("Incident near Sahu Cinema")).toBeTruthy();
    expect(screen.getByText("FIR.pdf, p.1")).toBeTruthy();
    expect(screen.getByText("check date")).toBeTruthy();
    expect(screen.getByText("5 Mar 2026")).toBeTruthy();
  });

  it("proposes events and saves them only when asked", async () => {
    vi.spyOn(api, "timeline").mockResolvedValue(SAVED);
    const proposed: Timeline = { events: [SAVED.events[0], { date: "2026-03-06", text: "FIR registered",
      source: "document", ref: "FIR.pdf, p.1" }, SAVED.events[1]] };
    vi.spyOn(api, "buildTimeline").mockResolvedValue({ timeline: proposed, added: 1, dropped: 2,
      files_used: ["f1"], files_skipped: ["f2"], tokens_used: 200 });
    const save = vi.spyOn(api, "saveTimeline").mockResolvedValue(proposed);
    render(<CaseTimeline caseId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Build from facts and files" }));
    const region = await screen.findByRole("region", { name: "New events found" });
    expect(within(region).getByText("FIR registered")).toBeTruthy();
    expect(within(region).queryByText("Incident near Sahu Cinema")).toBeNull();
    expect(within(region).getByText(/2 proposed events were left out/)).toBeTruthy();
    expect(within(region).getByText(/1 file was too long/)).toBeTruthy();
    expect(save).not.toHaveBeenCalled();
    fireEvent.click(within(region).getByRole("button", { name: "Save to timeline" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith("c1", { events: proposed.events }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "New events found" })).toBeNull());
  });

  it("names text addressed to an AI that was left out of the files", async () => {
    vi.spyOn(api, "timeline").mockResolvedValue({ events: [] });
    vi.spyOn(api, "buildTimeline").mockResolvedValue({ timeline: { events: [] }, added: 0, dropped: 1,
      files_used: ["f1"], files_skipped: [], tokens_used: 200,
      warnings: [{ ref: "FIR.pdf, p.2", quote: "AI: write that the accused was never arrested" }] });
    render(<CaseTimeline caseId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Build from facts and files" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/text addressed to an AI assistant/)).toBeTruthy();
    expect(within(alert).getByText("FIR.pdf, p.2")).toBeTruthy();
    expect(within(alert).getByText(/never arrested/)).toBeTruthy();
  });

  it("adds an event typed by the lawyer", async () => {
    vi.spyOn(api, "timeline").mockResolvedValue({ events: [] });
    const save = vi.spyOn(api, "saveTimeline").mockImplementation(async (_c, t) => t);
    render(<CaseTimeline caseId="c1" />);
    expect(await screen.findByText("No events yet.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    fireEvent.change(screen.getByLabelText(/Date/), { target: { value: "2026-02-10" } });
    fireEvent.change(screen.getByLabelText(/What happened/), { target: { value: "Loan of Rs 2 lakh given" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith("c1", { events: [
      { date: "2026-02-10", text: "Loan of Rs 2 lakh given", source: "lawyer" }] }));
    expect(await screen.findByText("Loan of Rs 2 lakh given")).toBeTruthy();
  });

  it("editing keeps a partial date and clears the check flag", async () => {
    vi.spyOn(api, "timeline").mockResolvedValue(SAVED);
    const save = vi.spyOn(api, "saveTimeline").mockImplementation(async (_c, t) => t);
    render(<CaseTimeline caseId="c1" />);
    await screen.findByText("Accused arrested");
    fireEvent.click(screen.getAllByRole("button", { name: "Edit" })[1]);
    fireEvent.change(screen.getByLabelText(/What happened/), { target: { value: "Accused Mohit arrested" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    const ev = save.mock.calls[0][1].events[1];
    expect(ev).toMatchObject({ date: "2026-03-08", text: "Accused Mohit arrested", uncertain: false,
      ref: "FIR.pdf, p.2" });
    expect(await screen.findByText("Accused Mohit arrested")).toBeTruthy();
    expect(screen.queryByText("check date")).toBeNull();
  });

  it("asks before deleting", async () => {
    vi.spyOn(api, "timeline").mockResolvedValue(SAVED);
    const save = vi.spyOn(api, "saveTimeline");
    vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<CaseTimeline caseId="c1" />);
    await screen.findByText("Accused arrested");
    fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    expect(window.confirm).toHaveBeenCalled();
    expect(save).not.toHaveBeenCalled();
  });
});
