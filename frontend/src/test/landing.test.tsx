import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../App";
import { layoutConstellation, type ConstellationData } from "../components/Constellation";
import { I18nProvider } from "../lib/i18n";
import { LANDING } from "../lib/landing";
import { Landing } from "../pages/Landing";

function reduceMotion() {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: (q: string) => ({ matches: q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {} }),
  });
}

afterEach(() => {
  try { localStorage.clear(); sessionStorage.clear(); } catch { /* ignore */ }
});

const DATA: ConstellationData = {
  acts: [
    { title: "The Industrial Relations Code, 2020", short: "IRC 2020", domain: "labor",
      sections: [["70", "Conditions precedent to retrenchment"], ["2", "Definitions"]] },
    { title: "The Code on Wages, 2019", short: "Code on Wages 2019", domain: "labor", sections: [["17", "Time limit"]] },
  ],
};

describe("Landing", () => {
  it("shows the headline, the finished example (reduced motion) and both calls to action", () => {
    reduceMotion();
    render(<I18nProvider><MemoryRouter><Landing /></MemoryRouter></I18nProvider>);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Behind every answer, a section of law.");
    expect(screen.getByText("Industrial Disputes Act, 1947, s.25F")).toBeTruthy();
    expect(screen.getByText("Not in the sources, verify before citing")).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Sign in" })[0].getAttribute("href")).toBe("/login");
    expect(screen.getAllByRole("link", { name: "Join with invite" })[0].getAttribute("href")).toBe("/invite");
  });

  it("switches to Hindi", () => {
    reduceMotion();
    render(<I18nProvider><MemoryRouter><Landing /></MemoryRouter></I18nProvider>);
    fireEvent.click(screen.getByRole("button", { name: "हिं" }));
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("हर जवाब के पीछे क़ानून की एक धारा।");
  });

  it("has the same structure in both languages, and counts come from the data", () => {
    const shape = (c: typeof LANDING.en) => [c.demo.stages.length, c.demo.missing.length, c.product.callouts.length,
      c.how.steps.length, c.safeguards.items.length, c.roles.items.length, c.faq.items.length];
    expect(shape(LANDING.hi)).toEqual(shape(LANDING.en));
    expect(LANDING.en.hero.lead("1,850", 13)).toContain("1,850 provisions across 13 Acts");
  });
});

describe("constellation layout", () => {
  it("places one point per section and joins neighbouring Acts, the same way every time", () => {
    const a = layoutConstellation(DATA);
    const b = layoutConstellation(DATA);
    expect(a.index).toHaveLength(3);
    expect(a.positions).toHaveLength(9);
    expect(Array.from(a.positions)).toEqual(Array.from(b.positions));
    expect(a.actRanges).toEqual([[0, 2], [2, 1]]);
    expect(a.links).toHaveLength(6);          // two Acts: one line between their clusters
  });
});

describe("routing", () => {
  it("signed-out visitors at / get the home page", async () => {
    reduceMotion();
    window.history.pushState({}, "", "/");
    render(<App />);
    expect(await screen.findByRole("heading", { level: 1 })).toBeTruthy();
    expect(screen.getAllByText("Safeguards").length).toBeGreaterThan(0);
  });
});
