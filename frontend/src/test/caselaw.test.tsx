import { render, screen } from "@testing-library/react";
import { CaseLawList, SourcesPanel } from "../components/AnswerView";
import type { QueryResponse } from "../lib/api";

const CASES = [{ title: "A v B", court: "Supreme Court of India", date: "2020-01-01",
  url: "https://indiankanoon.org/doc/1/" }];

describe("Indian Kanoon case law (API terms: their logo on top of their results)", () => {
  it("shows the unaltered logo above the judgments, with links", () => {
    const { container } = render(<CaseLawList cases={CASES} />);
    const logo = screen.getByAltText("powered by IKanoon") as HTMLImageElement;
    expect(logo.getAttribute("src")).toBe("/images/ikanoon/ikanoon6_powered_transparent.png");
    expect(logo.getAttribute("width")).toBe("150");
    expect(logo.getAttribute("height")).toBe("61");
    const link = screen.getByRole("link", { name: "A v B" });
    expect(link.getAttribute("href")).toBe("https://indiankanoon.org/doc/1/");
    expect(link.getAttribute("rel")).toContain("noopener");
    // logo comes before the list
    const section = container.querySelector(".case-law")!;
    expect(section.firstElementChild?.className).toBe("ik-logo");
  });

  it("shows the court, date and the search's matched words, marked as not the holding", () => {
    render(<CaseLawList cases={[{ ...CASES[0], snippet: "refund of the security deposit" }]} />);
    expect(screen.getByText(/Supreme Court of India, 2020-01-01/)).toBeTruthy();
    const snippet = screen.getByText("refund of the security deposit", { exact: false });
    expect(snippet.textContent).toBe("Matched in the search (not what the court held): refund of the security deposit");
  });

  it("shows nothing (and no logo) without case law", () => {
    const { container } = render(<CaseLawList cases={[]} />);
    expect(container.innerHTML).toBe("");
  });

  it("sources panel shows the case law block", () => {
    const result = { sources: ["BNS 2023 — Section 115"], source_status: {}, case_law: CASES } as unknown as QueryResponse;
    render(<SourcesPanel result={result} />);
    expect(screen.getByText("Related judgments")).toBeTruthy();
    expect(screen.getByAltText("powered by IKanoon")).toBeTruthy();
  });
});
