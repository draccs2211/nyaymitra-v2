import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { App } from "../App";
import { BADGE_REFRESH_MS, Layout } from "../components/Layout";
import { api, setToken, type ApprovalRow } from "../lib/api";
import { AuthProvider } from "../lib/auth";

const me = { id: "u1", name: "Asha Rao", email: "a@b.in", role: "associate" as const, firm_id: null };

beforeEach(() => {
  sessionStorage.clear();
  vi.spyOn(api, "cases").mockResolvedValue([]);
  vi.spyOn(api, "caseFacts").mockResolvedValue({ summary: "", items: [] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  setToken(null);
  window.history.pushState({}, "", "/");
});

describe("lazy pages", () => {
  it("a signed-in page loaded on demand renders inside the app shell", async () => {
    setToken("t");
    vi.spyOn(api, "me").mockResolvedValue(me);
    const approvals = vi.spyOn(api, "approvals").mockResolvedValue([{} as ApprovalRow, {} as ApprovalRow]);
    window.history.pushState({}, "", "/cases");
    render(<App />);
    expect(await screen.findByRole("heading", { level: 1, name: "Cases" })).toBeTruthy();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeTruthy();
    expect(await screen.findByLabelText("2")).toBeTruthy();        // review badge

    // moving between pages other than the review queue does not reload the whole pending list
    fireEvent.click(screen.getByRole("link", { name: /Research/ }));
    expect(await screen.findByLabelText(/Ask a legal question/)).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: /^Cases$/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Cases" })).toBeTruthy();
    expect(approvals.mock.calls.filter(([s]) => s === "pending")).toHaveLength(1);
  });

  it("a public page loaded on demand renders for signed-out visitors", async () => {
    window.history.pushState({}, "", "/privacy");
    render(<App />);
    expect(await screen.findByRole("heading", { level: 1 })).toBeTruthy();
  });
});

describe("review badge", () => {
  const renderShell = (path: string) => render(
    <AuthProvider><MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<p>home</p>} />
          <Route path="cases" element={<p>cases</p>} />
          <Route path="review" element={<p>queue</p>} />
        </Route>
      </Routes>
    </MemoryRouter></AuthProvider>,
  );

  it("is fetched once, then again only when the review queue is opened or left", async () => {
    const approvals = vi.spyOn(api, "approvals").mockResolvedValue([]);
    renderShell("/");
    await waitFor(() => expect(approvals).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("link", { name: /^Cases$/ }));
    await screen.findByText("cases");
    expect(approvals).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("link", { name: /Review queue/ }));
    await screen.findByText("queue");
    await waitFor(() => expect(approvals).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("link", { name: /Research/ }));
    await screen.findByText("home");
    await waitFor(() => expect(approvals).toHaveBeenCalledTimes(3));
  });

  it("refreshes on a one-minute timer", async () => {
    vi.useFakeTimers();
    const approvals = vi.spyOn(api, "approvals").mockResolvedValue([]);
    renderShell("/");
    expect(approvals).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(BADGE_REFRESH_MS - 100); });
    expect(approvals).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(approvals).toHaveBeenCalledTimes(2);
  });
});
