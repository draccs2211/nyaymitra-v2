import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Progress } from "../components/Progress";
import { api, ApiError, NetworkError, QUERY_TIMEOUT_MS, type QueryResponse, type RunProgress } from "../lib/api";
import { Workspace } from "../pages/Workspace";

const answer = {
  session_id: "s1", response: "**Summary**\nRetrenchment needs notice.", confidence_score: 0.8, legal_domain: "labour",
  missing_facts: [], uncertainties: [], questions_for_lawyer: [], sources: [], next_steps: [], has_document: false,
  document_hindi: null, document_english: null, is_emergency: false, urgency_level: "", human_approval_needed: false,
  source_status: {}, missing_fields: [], unverified_citations: [], tokens_used: 10, run_id: "r1",
  approval_status: "not_required", case_facts: { summary: "", items: [] }, facts_changes: [], facts_status: "unchanged",
  response_time_ms: 5,
} as QueryResponse;

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const progress = (stage: string): RunProgress => ({ run_id: "x", status: "running", stage, next: [] });
const activeStep = () => document.querySelector(".progress [aria-current=step]")?.textContent;

beforeEach(() => {
  sessionStorage.clear();
  vi.spyOn(api, "cases").mockResolvedValue([]);
  vi.spyOn(api, "caseFacts").mockResolvedValue({ summary: "", items: [] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const renderWorkspace = () => render(<MemoryRouter><Workspace /></MemoryRouter>);
const askQuestion = (text: string) => {
  const box = screen.getByLabelText(/Ask a legal question/);
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: "Enter" });
};

describe("Progress while an answer is prepared", () => {
  it("counts the seconds and says how long answers usually take", () => {
    vi.useFakeTimers();
    render(<Progress stage="researching" startedAt={Date.now()} />);
    expect(screen.getByText("0 s")).toBeTruthy();
    expect(screen.getByText("Answers usually take about 30–60 seconds.")).toBeTruthy();
    act(() => { vi.advanceTimersByTime(3000); });
    expect(screen.getByText("3 s")).toBeTruthy();
    expect(screen.getByText("Research").closest("li")?.getAttribute("aria-current")).toBe("step");
  });

  it("shows no counter without a start time", () => {
    render(<Progress stage="analysing" />);
    expect(screen.queryByText(/Answers usually take/)).toBeNull();
  });
});

describe("Workspace progress polling", () => {
  it("waits for each progress reply before the next request, and never moves a stage back", async () => {
    vi.useFakeTimers();
    const run = deferred<QueryResponse>();
    vi.spyOn(api, "query").mockReturnValue(run.promise);
    const replies = [deferred<RunProgress>(), deferred<RunProgress>(), deferred<RunProgress>()];
    let n = 0;
    const poll = vi.spyOn(api, "runProgress").mockImplementation(() => replies[n++]!.promise);
    renderWorkspace();
    askQuestion("Fired without notice");
    expect(screen.getByText("Working on your question…")).toBeTruthy();
    expect(screen.getByText("Answers usually take about 30–60 seconds.")).toBeTruthy();

    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(poll).toHaveBeenCalledTimes(1);               // the first reply has not come: no second request
    expect(screen.getByText("5 s")).toBeTruthy();

    await act(async () => { replies[0]!.resolve(progress("analysing")); });
    expect(activeStep()).toBe("Analysis");
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(poll).toHaveBeenCalledTimes(2);

    await act(async () => { replies[1]!.resolve(progress("researching")); });   // a late, older reply
    expect(activeStep()).toBe("Analysis");
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    await act(async () => { replies[2]!.resolve(progress("verifying")); });
    expect(activeStep()).toBe("Citation check");

    await act(async () => { run.resolve(answer); });
    expect(screen.getByText("Retrenchment needs notice.")).toBeTruthy();
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(poll).toHaveBeenCalledTimes(3);               // stopped with the answer
  });
});

describe("Workspace when the question gets no reply", () => {
  it("a timed-out question says so and Try again sends it once more", async () => {
    const query = vi.spyOn(api, "query")
      .mockRejectedValueOnce(new NetworkError(true, "timeout"))
      .mockResolvedValueOnce(answer);
    vi.spyOn(api, "runProgress").mockRejectedValue(new Error("not started"));
    renderWorkspace();
    askQuestion("Fired without notice");
    expect(await screen.findByText(/No answer after 3 minutes/)).toBeTruthy();
    expect((screen.getByLabelText(/Ask a legal question/) as HTMLTextAreaElement).value).toBe("Fired without notice");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Retrenchment needs notice.")).toBeTruthy();
    expect(query).toHaveBeenCalledTimes(2);
    expect(query.mock.calls[1]![0]).toMatchObject({ query: "Fired without notice" });
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("a dropped connection has its own message and a Try again button", async () => {
    vi.spyOn(api, "query").mockRejectedValue(new NetworkError(false, "Failed to fetch"));
    vi.spyOn(api, "runProgress").mockRejectedValue(new Error("not started"));
    renderWorkspace();
    askQuestion("Bail for BNS 303");
    expect(await screen.findByText(/The connection dropped/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("a server error keeps its message and offers no Try again", async () => {
    vi.spyOn(api, "query").mockRejectedValue(new ApiError(429, "Daily token budget reached"));
    vi.spyOn(api, "runProgress").mockRejectedValue(new Error("not started"));
    renderWorkspace();
    askQuestion("Bail for BNS 303");
    expect(await screen.findByText("Daily token budget reached")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });
});

describe("Workspace new case", () => {
  it("a double click on Save (or Enter then Save) makes one case", async () => {
    const made = deferred<{ id: string; title: string }>();
    const create = vi.spyOn(api, "createCase").mockReturnValue(made.promise);
    renderWorkspace();
    fireEvent.click(screen.getByRole("button", { name: "+ New case" }));
    const title = screen.getByPlaceholderText("Case title");
    fireEvent.change(title, { target: { value: "Ramesh v ABC" } });
    fireEvent.keyDown(title, { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: "Saving…" }));
    fireEvent.click(screen.getByRole("button", { name: "Saving…" }));
    expect(create).toHaveBeenCalledTimes(1);
    expect((screen.getByRole("button", { name: "Saving…" }) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => { made.resolve({ id: "c9", title: "Ramesh v ABC" }); });
    await waitFor(() => expect(screen.queryByPlaceholderText("Case title")).toBeNull());
    expect(create).toHaveBeenCalledTimes(1);
  });
});

describe("api.query time limit", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("only the question request carries a time limit of about three minutes", async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve([]) });
    vi.stubGlobal("fetch", fetch);
    await api.query({ query: "q", jurisdiction: "IN" });
    await api.me();
    expect(fetch.mock.calls[0]![1].signal).toBeInstanceOf(AbortSignal);
    expect(fetch.mock.calls[1]![1].signal).toBeUndefined();
    expect(QUERY_TIMEOUT_MS).toBe(180_000);
  });

  it("a timeout and a dropped connection become NetworkError; an HTTP error stays ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new DOMException("timed out", "TimeoutError")));
    await expect(api.query({ query: "q", jurisdiction: "IN" })).rejects.toMatchObject({ name: "NetworkError", timedOut: true });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api.query({ query: "q", jurisdiction: "IN" })).rejects.toMatchObject({ name: "NetworkError", timedOut: false });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 500, json: () => Promise.resolve({ detail: "boom" }) }));
    await expect(api.query({ query: "q", jurisdiction: "IN" })).rejects.toBeInstanceOf(ApiError);
  });

  it("aborts a request that runs past the limit", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => new Promise((_, reject) => {
      init.signal!.addEventListener("abort", () => reject(init.signal!.reason));
    })));
    const pending = api.query({ query: "q", jurisdiction: "IN" });
    const outcome = expect(pending).rejects.toMatchObject({ name: "NetworkError", timedOut: true });
    await vi.advanceTimersByTimeAsync(QUERY_TIMEOUT_MS + 10);
    await outcome;
  });
});
