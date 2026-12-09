import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { api, type FirmSummary, type Me, type Member } from "../lib/api";
import * as auth from "../lib/auth";
import { Firm, inviteLink, usagePercent } from "../pages/Firm";

const admin: Me = { id: "u1", name: "Asha Admin", email: "asha@firm.in", role: "admin", firm_id: "f1" };
const summary: FirmSummary = { id: "f1", name: "Sharma & Co", plan: "free", members: 2, active_members: 2,
  tokens_used_today: 150000, queries_today: 12, daily_token_budget: 2000000 };
const members: Member[] = [
  { ...admin, is_active: true, created_at: null, last_active: null, queries_30d: 0 },
  { id: "u2", name: "Ravi", email: "ravi@firm.in", role: "associate", is_active: true, created_at: null,
    last_active: "2026-11-28T10:00:00", queries_30d: 7 },
];

function mockAuth(user: Me) {
  vi.spyOn(auth, "useAuth").mockReturnValue({ user, loading: false } as ReturnType<typeof auth.useAuth>);
}

function mockApi() {
  vi.spyOn(api, "firm").mockResolvedValue(summary);
  vi.spyOn(api, "members").mockResolvedValue(members);
  vi.spyOn(api, "invites").mockResolvedValue([]);
}

afterEach(() => vi.restoreAllMocks());

describe("firm helpers", () => {
  it("builds the invite link the Invite page reads", () => {
    expect(inviteLink("a b", "https://app.example")).toBe("https://app.example/invite?token=a%20b");
  });
  it("caps usage percent and handles no limit", () => {
    expect(usagePercent(150000, 2000000)).toBe(8);
    expect(usagePercent(5, 0)).toBe(0);
    expect(usagePercent(3000, 1000)).toBe(100);
  });
});

describe("Firm page", () => {
  it("warns when search ranking is paused by the reranker's limit", async () => {
    mockAuth(admin);
    mockApi();
    vi.spyOn(api, "firm").mockResolvedValue({ ...summary,
      reranker: { state: "paused", paused_for_seconds: 550, last_error_status: 429, last_error_at: null } });
    render(<MemoryRouter><Firm /></MemoryRouter>);
    const note = await screen.findByRole("status");
    expect(note.textContent).toContain("usage limit was reached");
    expect(note.textContent).toContain("about 10 min");
  });

  it("says nothing about ranking when it works", async () => {
    mockAuth(admin);
    mockApi();
    vi.spyOn(api, "firm").mockResolvedValue({ ...summary, reranker: { state: "ok" } });
    render(<MemoryRouter><Firm /></MemoryRouter>);
    expect(await screen.findByText("Sharma & Co")).toBeTruthy();
    expect(screen.queryByText(/Search ranking/)).toBeNull();
  });

  it("warns when Indian Kanoon refused the last case-law search", async () => {
    mockAuth(admin);
    mockApi();
    vi.spyOn(api, "firm").mockResolvedValue({ ...summary, reranker: { state: "ok" },
      case_law_search: { state: "refused", last_error_at: "2026-12-09T10:00:00+00:00" } });
    render(<MemoryRouter><Firm /></MemoryRouter>);
    const note = await screen.findByRole("status");
    expect(note.textContent).toContain("refused the last request");
    expect(note.textContent).toContain("prepaid balance");
  });

  it("says nothing about case-law search when it works", async () => {
    mockAuth(admin);
    mockApi();
    vi.spyOn(api, "firm").mockResolvedValue({ ...summary, reranker: { state: "ok" }, case_law_search: { state: "ok" } });
    render(<MemoryRouter><Firm /></MemoryRouter>);
    expect(await screen.findByText("Sharma & Co")).toBeTruthy();
    expect(screen.queryByText(/Case-law search/)).toBeNull();
  });

  it("shows usage and members; cannot change own role", async () => {
    mockAuth(admin);
    mockApi();
    render(<MemoryRouter><Firm /></MemoryRouter>);
    expect(await screen.findByText("Sharma & Co")).toBeTruthy();
    expect(await screen.findByText("1,50,000 of 20,00,000 tokens")).toBeTruthy();
    expect(screen.getByText("Asha Admin (You)")).toBeTruthy();
    const roleSelects = screen.getAllByLabelText("Role").filter((el) => el.id.startsWith("role-"));
    expect(roleSelects[0].hasAttribute("disabled")).toBe(true);
    expect(roleSelects[1].hasAttribute("disabled")).toBe(false);
  });

  it("creates an invite and shows the one-time code", async () => {
    mockAuth(admin);
    mockApi();
    const invite = vi.spyOn(api, "invite").mockResolvedValue(
      { invite_token: "CODE123", email: "new@firm.in", role: "senior", expires_at: "2026-12-06T10:00:00" });
    render(<MemoryRouter><Firm /></MemoryRouter>);
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "new@firm.in" } });
    fireEvent.change(screen.getByLabelText("Role", { selector: "#inv-role" }), { target: { value: "senior" } });
    fireEvent.click(screen.getByRole("button", { name: "Create invite" }));
    await waitFor(() => expect(invite).toHaveBeenCalledWith("new@firm.in", "senior"));
    expect(await screen.findByText("CODE123")).toBeTruthy();
    expect(screen.getByText(/shown only once/)).toBeTruthy();
  });

  it("asks before deactivating", async () => {
    mockAuth(admin);
    mockApi();
    const update = vi.spyOn(api, "updateMember").mockResolvedValue({ id: "u2", role: "associate", is_active: false });
    render(<MemoryRouter><Firm /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Deactivate" }));
    expect(update).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(update).toHaveBeenCalledWith("u2", { is_active: false }));
  });

  it("is admin only", () => {
    mockAuth({ ...admin, role: "senior" });
    mockApi();
    render(<MemoryRouter><Firm /></MemoryRouter>);
    expect(screen.queryByText("Invite a colleague")).toBeNull();
    expect(api.firm).not.toHaveBeenCalled();
  });
});
