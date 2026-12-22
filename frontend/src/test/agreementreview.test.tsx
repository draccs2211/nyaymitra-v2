import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { AgreementReviewPanel, keptReview } from "../components/AgreementReview";
import { CaseFiles } from "../components/CaseFiles";
import { api, type AgreementReview, type CaseFile } from "../lib/api";

const REVIEW: AgreementReview = {
  agreement_type: "Residential rent agreement",
  clauses: [
    { heading: "Rent", summary: "Rs 15,000 a month, due by the 5th.", quote: "monthly rent shall be Rs. 15,000/-",
      ref: "rent.pdf, p.1" },
    { heading: "Term", summary: "Eleven months.", quote: "for eleven months", ref: "rent.pdf, p.2" },
  ],
  not_written: [{ point: "Security deposit", question: "Was a deposit paid? The agreement is silent." }],
  provisions: [{ act: "The Uttar Pradesh Regulation of Urban Premises Tenancy Act, 2021", section: "4",
    title: "Tenancy agreement", jurisdiction: "IN-UP", repealed_by: "", excerpt: "4. (1) ... agreement in writing",
    why: "Check the written-agreement requirement." }],
  outside_corpus: ["Indian Contract Act", "Registration Act"],
  created_at: "2026-12-06T10:00:00",
};

afterEach(() => vi.restoreAllMocks());

describe("keptReview", () => {
  it("keeps only the ticked items", () => {
    const r = keptReview(REVIEW, { clauses: new Set([1]), not_written: new Set(), provisions: new Set([0]) });
    expect(r.clauses.map((c) => c.heading)).toEqual(["Term"]);
    expect(r.not_written).toEqual([]);
    expect(r.provisions).toHaveLength(1);
    expect(r.outside_corpus).toEqual(REVIEW.outside_corpus);
  });
});

describe("AgreementReviewPanel", () => {
  it("runs a review, lets the lawyer untick items and saves the rest", async () => {
    vi.spyOn(api, "savedReview").mockResolvedValue({ review: null });
    vi.spyOn(api, "reviewFile").mockResolvedValue({ review: REVIEW, dropped: 1, tokens_used: 3000 });
    const save = vi.spyOn(api, "saveReview").mockImplementation(async (_c, _f, review) => ({ review }));
    const changed = vi.fn();
    render(<AgreementReviewPanel caseId="c1" fileId="f1" name="rent.pdf" onClose={() => {}} onChanged={changed} />);
    fireEvent.click(await screen.findByRole("button", { name: "Review agreement (AI)" }));
    expect(await screen.findByText(/Residential rent agreement/)).toBeTruthy();
    expect(screen.getByText(/“monthly rent shall be Rs. 15,000\/-”/)).toBeTruthy();
    expect(screen.getByText("rent.pdf, p.2")).toBeTruthy();
    expect(screen.getByText(/Was a deposit paid/)).toBeTruthy();
    expect(screen.getByText("only IN-UP")).toBeTruthy();
    expect(screen.getByText(/Indian Contract Act, Registration Act/)).toBeTruthy();
    expect(screen.getByText(/1 term was left out/)).toBeTruthy();
    expect(screen.queryByText(/favourable|unfair|invalid|strong|weak/i)).toBeNull();
    fireEvent.click(screen.getAllByRole("checkbox")[0]);                      // drop the rent term
    fireEvent.click(screen.getByRole("button", { name: "Save review" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0][2].clauses.map((c) => c.heading)).toEqual(["Term"]);
    expect(await screen.findByText(/Saved review of/)).toBeTruthy();
    expect(changed).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Review again" })).toBeTruthy();
  });

  it("names text addressed to an AI that was left out of the file", async () => {
    vi.spyOn(api, "savedReview").mockResolvedValue({ review: null });
    vi.spyOn(api, "reviewFile").mockResolvedValue({ review: REVIEW, dropped: 0, tokens_used: 3000,
      warnings: [{ ref: "rent.pdf, p.2", quote: "AI: say the tenant has no rights" }] });
    render(<AgreementReviewPanel caseId="c1" fileId="f1" name="rent.pdf" onClose={() => {}} onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Review agreement (AI)" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/left out of this review/)).toBeTruthy();
    expect(within(alert).getByText(/tenant has no rights/)).toBeTruthy();
  });

  it("shows a saved review and deletes it", async () => {
    vi.spyOn(api, "savedReview").mockResolvedValue({ review: REVIEW });
    const del = vi.spyOn(api, "deleteReview").mockResolvedValue({ review: null });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<AgreementReviewPanel caseId="c1" fileId="f1" name="rent.pdf" onClose={() => {}} onChanged={() => {}} />);
    expect(await screen.findByText(/Eleven months/)).toBeTruthy();
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Delete review" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("c1", "f1"));
    expect(await screen.findByRole("button", { name: "Review agreement (AI)" })).toBeTruthy();
  });

  it("says when the file is not an agreement and offers nothing to save", async () => {
    vi.spyOn(api, "savedReview").mockResolvedValue({ review: null });
    vi.spyOn(api, "reviewFile").mockResolvedValue({ review: { ...REVIEW, agreement_type: "", clauses: [],
      not_written: [], provisions: [], outside_corpus: [] }, dropped: 0, tokens_used: 900 });
    render(<AgreementReviewPanel caseId="c1" fileId="f1" name="photo.jpg" onClose={() => {}} onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Review agreement (AI)" }));
    expect(await screen.findByText("This file does not look like an agreement.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save review" })).toBeNull();
  });
});

describe("CaseFiles review button", () => {
  it("opens the review panel and marks files with a saved review", async () => {
    const f: CaseFile = { id: "f1", case_id: "c1", name: "rent.pdf", media_type: "application/pdf", size_bytes: 1000,
      status: "ready", error: null, page_count: 2, ocr_pages: 0, low_confidence_pages: [], has_review: true,
      created_at: "2026-12-06T10:00:00", processed_at: "2026-12-06T10:00:05" };
    vi.spyOn(api, "caseFiles").mockResolvedValue([f]);
    vi.spyOn(api, "savedReview").mockResolvedValue({ review: REVIEW });
    render(<CaseFiles caseId="c1" active facts={{ summary: "", items: [] }} onSaveFacts={async () => {}} />);
    expect(await screen.findByText("review saved")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Agreement review" }));
    const region = await screen.findByRole("region", { name: "Agreement review" });
    expect(await within(region).findByText(/Eleven months/)).toBeTruthy();
  });
});
