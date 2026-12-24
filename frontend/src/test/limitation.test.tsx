import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { LimitationCard, resetLimitationInfoCache } from "../components/LimitationCard";
import { api, type LimitationArticle, type LimitationDeadline, type LimitationInfo } from "../lib/api";
import { daysUntil } from "../lib/format";

const ART = (number: string, periods: string[], extra: Partial<LimitationArticle> = {}): LimitationArticle => ({
  number, title: `Title ${number}`, division: "First Division — Suits", description: `Description ${number}`,
  period_text: periods.join(". ") + ".", time_from: `Runs from ${number}.`,
  periods: periods.map((text) => ({ text, countable: true })), ...extra,
});

const INFO: LimitationInfo = {
  articles: [ART("19", ["Three years"]), ART("113", ["Three years"]), ART("116", ["Ninety days", "Thirty days"])],
  check_sections: [{ section: "4", title: "Expiry of prescribed period when court is closed" },
    { section: "5", title: "Extension of prescribed period in certain cases" }],
  s12_title: "Exclusion of time in legal proceedings", s29_title: "Savings",
};

const DEADLINE: LimitationDeadline = {
  id: "d1", proceeding: "Suit to recover the loan", article: "19", article_title: "Title 19", period_index: 0,
  period_text: "Three years", start_date: "2024-02-10", start_note: "Loan given", last_date: "2099-02-10",
  created_at: "2026-12-06T10:00:00",
};

afterEach(() => { vi.restoreAllMocks(); resetLimitationInfoCache(); });

describe("daysUntil", () => {
  it("counts whole days, negative once passed", () => {
    const today = new Date(2026, 11, 6);
    expect(daysUntil("2026-12-06", today)).toBe(0);
    expect(daysUntil("2026-12-31", today)).toBe(25);
    expect(daysUntil("2027-03-01", today)).toBe(85);
    expect(daysUntil("2026-12-01", today)).toBe(-5);
  });
});

describe("LimitationCard", () => {
  it("lists deadlines with days left, the counting rule and sections to check", async () => {
    vi.spyOn(api, "limitation").mockResolvedValue({ deadlines: [DEADLINE,
      { ...DEADLINE, id: "d2", proceeding: "Old appeal", last_date: "2020-01-01" }] });
    vi.spyOn(api, "limitationInfo").mockResolvedValue(INFO);
    render(<LimitationCard caseId="c1" />);
    expect(await screen.findByText("Suit to recover the loan")).toBeTruthy();
    expect(screen.getByText(/days left/)).toBeTruthy();
    expect(screen.getByText("date passed")).toBeTruthy();
    expect(screen.getByText(/start day not counted \(s.12\(1\), “Exclusion of time in legal proceedings”\)/)).toBeTruthy();
    expect(screen.getAllByText("Check before relying (ss.4–24)")).toHaveLength(2);
    expect(screen.getAllByText(/s.4 — Expiry of prescribed period/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/time-barred|in time/i)).toBeNull();                 // no verdicts
  });

  it("suggests Articles, prefills the start from the timeline and saves the lawyer's choice", async () => {
    vi.spyOn(api, "limitation").mockResolvedValue({ deadlines: [] });
    vi.spyOn(api, "limitationInfo").mockResolvedValue(INFO);
    const suggest = vi.spyOn(api, "suggestArticles").mockResolvedValue({ special_law: true, tokens_used: 9000,
      suggestions: [{ article: INFO.articles[0], why: "Money lent.",
        start_event: { date: "2024-02-10", text: "Loan of Rs 2 lakh given" } }] });
    const add = vi.spyOn(api, "addDeadline").mockResolvedValue({ deadlines: [DEADLINE] });
    render(<LimitationCard caseId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Add deadline" }));
    const form = screen.getByRole("form", { name: "Add deadline" });
    fireEvent.change(within(form).getByLabelText("Proceeding"), { target: { value: "Suit to recover the loan" } });
    fireEvent.click(within(form).getByRole("button", { name: "Suggest Articles (AI)" }));
    await waitFor(() => expect(suggest).toHaveBeenCalledWith("c1", "Suit to recover the loan"));
    expect(await within(form).findByText(/another law may set its own period/)).toBeTruthy();
    expect(within(form).getByText("Money lent.")).toBeTruthy();
    fireEvent.click(within(form).getByRole("radio"));
    expect((within(form).getByLabelText(/Start date/) as HTMLInputElement).value).toBe("2024-02-10");
    fireEvent.click(within(form).getByRole("button", { name: "Count and save" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith("c1", { proceeding: "Suit to recover the loan",
      article: "19", period_index: 0, start_date: "2024-02-10", start_note: "Loan of Rs 2 lakh given" }));
    expect(await screen.findByText("Suit to recover the loan")).toBeTruthy();
  });

  it("lets the lawyer choose an Article and one of its periods without the AI", async () => {
    vi.spyOn(api, "limitation").mockResolvedValue({ deadlines: [] });
    vi.spyOn(api, "limitationInfo").mockResolvedValue(INFO);
    const suggest = vi.spyOn(api, "suggestArticles");
    const add = vi.spyOn(api, "addDeadline").mockResolvedValue({ deadlines: [] });
    render(<LimitationCard caseId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Add deadline" }));
    const form = screen.getByRole("form", { name: "Add deadline" });
    fireEvent.change(within(form).getByLabelText("Proceeding"), { target: { value: "Appeal to the High Court" } });
    fireEvent.change(within(form).getByLabelText("Or choose the Article yourself"), { target: { value: "116" } });
    expect(within(form).getByText("Description 116")).toBeTruthy();
    fireEvent.change(within(form).getByLabelText("Period"), { target: { value: "1" } });
    fireEvent.change(within(form).getByLabelText(/Start date/), { target: { value: "2026-12-01" } });
    fireEvent.click(within(form).getByRole("button", { name: "Count and save" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith("c1", expect.objectContaining(
      { article: "116", period_index: 1, start_date: "2026-12-01" })));
    expect(suggest).not.toHaveBeenCalled();
  });
});

describe("LimitationCard: shared Articles list and busy delete", () => {
  it("fetches the fixed list of Articles once per page load, and again after a failure", async () => {
    vi.spyOn(api, "limitation").mockResolvedValue({ deadlines: [DEADLINE] });
    const info = vi.spyOn(api, "limitationInfo").mockRejectedValueOnce(new Error("offline")).mockResolvedValue(INFO);
    const first = render(<LimitationCard caseId="c1" />);
    expect(await screen.findByText("offline")).toBeTruthy();
    first.unmount();
    const second = render(<LimitationCard caseId="c1" />);                  // failed: tried again
    expect(await screen.findByRole("button", { name: "Add deadline" })).toBeTruthy();
    second.unmount();
    render(<LimitationCard caseId="c2" />);                                  // another case: from the cache
    expect(await screen.findByRole("button", { name: "Add deadline" })).toBeTruthy();
    expect(info).toHaveBeenCalledTimes(2);
  });

  it("deletes a deadline once while the delete is running", async () => {
    vi.spyOn(api, "limitation").mockResolvedValue({ deadlines: [DEADLINE] });
    vi.spyOn(api, "limitationInfo").mockResolvedValue(INFO);
    vi.spyOn(window, "confirm").mockReturnValue(true);
    let done: () => void = () => {};
    const del = vi.spyOn(api, "deleteDeadline").mockImplementation(
      () => new Promise((resolve) => { done = () => resolve({ deadlines: [] }); }));
    render(<LimitationCard caseId="c1" />);
    await screen.findByText("Suit to recover the loan");
    const button = screen.getByRole("button", { name: "Delete" }) as HTMLButtonElement;
    fireEvent.click(button);
    await waitFor(() => expect(button.disabled).toBe(true));
    fireEvent.click(button);
    await act(async () => { done(); });
    expect(del).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Suit to recover the loan")).toBeNull();
  });
});
