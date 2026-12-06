import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import config from "../../../backend/config.py?raw";
import main from "../../../backend/main.py?raw";
import { PRIVACY, TERMS, type Block } from "../lib/legal";
import { Legal } from "../pages/Legal";

const text = (blocks: Block[]): string => blocks.map((b) =>
  typeof b === "string" ? b : "list" in b ? b.list.join(" ") : "note" in b ? b.note : b.table.flat().join(" "),
).join(" ");
const privacyText = PRIVACY.intro.join(" ") + PRIVACY.sections.map((s) => text(s.body)).join(" ");

/** Default value of an env-configured integer in backend/config.py, e.g. int(os.getenv("X", "90")). */
const configDefault = (name: string): number => {
  const m = config.match(new RegExp(`${name}\\s*=\\s*int\\(os\\.getenv\\("${name}",\\s*(?:"(\\d+)"|str\\(([\\d\\s*]+)\\))`));
  if (!m) throw new Error(`${name} not found in backend/config.py`);
  return m[1] ? Number(m[1]) : (m[2]!.split("*").reduce((a, x) => a * Number(x), 1));
};

describe("Privacy Policy matches the backend", () => {
  it("states the retention periods and sign-in lifetime the code uses", () => {
    expect(privacyText).toContain(`${configDefault("RETENTION_QUERY_LOG_DAYS")} days`);
    expect(privacyText).toContain(`${configDefault("RETENTION_AUDIT_DAYS")}-day`);
    expect(privacyText).toContain(`${configDefault("RETENTION_AUDIT_DAYS")} days`);
    expect(privacyText).toContain(`after ${configDefault("ACCESS_TOKEN_EXPIRE_MINUTES") / 60} hours`);
    expect(Number(config.match(/QUERY_CACHE_TTL = (\d+)/)![1]) / 3600).toBe(24);
    expect(privacyText).toContain("24 hours");
    expect(Number(main.match(/SESSION_TTL_SECONDS = (\d+)/)![1])).toBe(3600);
    expect(privacyText).toContain("1 hour after the last question");
    expect(privacyText).toContain(`${configDefault("RETENTION_CASE_FILES_DAYS")} days after the case is closed`);
  });
});

describe("Legal pages", () => {
  it("renders the privacy policy as a draft with contents and reviewer notes", () => {
    render(<MemoryRouter><Legal doc="privacy" /></MemoryRouter>);
    expect(screen.getByRole("heading", { level: 1, name: "Privacy Policy" })).toBeTruthy();
    expect(screen.getByText(/Not yet in effect/)).toBeTruthy();
    expect(screen.getAllByText(/Note for the reviewing lawyer/).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "Terms of Use" }).getAttribute("href")).toBe("/terms");
    expect(screen.getByRole("link", { name: "Who is responsible for which data" }).getAttribute("href")).toBe("#roles");
  });

  it("renders the terms", () => {
    render(<MemoryRouter><Legal doc="terms" /></MemoryRouter>);
    expect(screen.getByRole("heading", { level: 1, name: "Terms of Use" })).toBeTruthy();
    expect(screen.getByText(/Not legal advice/, { selector: "h2" })).toBeTruthy();
  });

  it("has unique section ids", () => {
    for (const d of [PRIVACY, TERMS]) {
      const ids = d.sections.map((s) => s.id);
      expect(new Set(ids).size).toBe(ids.length);
    }
  });
});
