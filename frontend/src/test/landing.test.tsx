import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "../App";
import { I18nProvider } from "../lib/i18n";
import { ACTS, LANDING } from "../lib/landing";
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

describe("Landing", () => {
  it("shows the hero, the finished demo (reduced motion) and both calls to action", () => {
    reduceMotion();
    render(<I18nProvider><MemoryRouter><Landing /></MemoryRouter></I18nProvider>);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Legal research that shows its work.");
    expect(screen.getByText("Industrial Disputes Act, 1947 · s.25F")).toBeTruthy();
    expect(screen.getByText("Not in the sources · verify before citing")).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Sign in" })[0].getAttribute("href")).toBe("/login");
    expect(screen.getAllByRole("link", { name: "Join with invite" })[0].getAttribute("href")).toBe("/invite");
  });

  it("switches to Hindi", () => {
    reduceMotion();
    render(<I18nProvider><MemoryRouter><Landing /></MemoryRouter></I18nProvider>);
    fireEvent.click(screen.getByRole("button", { name: "हिं" }));
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("कानूनी शोध, जो अपना आधार दिखाता है।");
  });

  it("has the same structure in both languages", () => {
    const shape = (c: typeof LANDING.en) => [c.demo.stages.length, c.demo.missing.length, c.features.items.length,
      c.how.steps.length, c.safeguards.items.length, c.roles.items.length, c.faq.items.length];
    expect(shape(LANDING.hi)).toEqual(shape(LANDING.en));
    expect(ACTS).toHaveLength(13);       // matches "Searching 13 Acts" in the demo
  });
});

describe("routing", () => {
  it("signed-out visitors at / get the home page", async () => {
    reduceMotion();
    window.history.pushState({}, "", "/");
    render(<App />);
    expect(await screen.findByRole("heading", { level: 1 })).toBeTruthy();
    expect(screen.getByText("Safeguards")).toBeTruthy();
  });
});
