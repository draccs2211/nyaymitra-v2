import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { vi } from "vitest";
import { appendSpoken, MAX_RECORDING_SECONDS, VoiceInput } from "../components/VoiceInput";
import { api } from "../lib/api";

class FakeRecorder {
  static last: FakeRecorder | null = null;
  state = "inactive";
  mimeType = "audio/webm;codecs=opus";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(public stream: unknown) { FakeRecorder.last = this; }
  start() { this.state = "recording"; }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["audio"], { type: "audio/webm" }) });
    this.onstop?.();
  }
}

const track = { stop: vi.fn() };
const w = window as unknown as { MediaRecorder?: unknown };
const nav = navigator as unknown as { mediaDevices?: unknown };

function Box({ initial = "" }: { initial?: string }) {
  const [q, setQ] = useState(initial);
  return (
    <>
      <textarea aria-label="question" value={q} onChange={(e) => setQ(e.target.value)} />
      <VoiceInput onText={setQ} maxLength={4000} />
    </>
  );
}

const box = () => (screen.getByLabelText("question") as HTMLTextAreaElement).value;

describe("Speak instead of typing (recording -> /api/transcribe)", () => {
  beforeEach(() => {
    w.MediaRecorder = FakeRecorder;
    nav.mediaDevices = { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [track] }) };
  });
  afterEach(() => {
    delete w.MediaRecorder;
    delete nav.mediaDevices;
    vi.restoreAllMocks();
    vi.useRealTimers();
    track.stop.mockClear();
  });

  it("is not shown where the browser cannot record", () => {
    delete w.MediaRecorder;
    render(<Box />);
    expect(screen.queryByRole("button", { name: /Speak/ })).toBeNull();
  });

  it("records, sends the audio on Stop and puts the words in the box without asking", async () => {
    const spy = vi.spyOn(api, "transcribe").mockResolvedValue({ text: "got a cheque that bounced" });
    render(<Box initial="My client" />);
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    await screen.findByRole("button", { name: /Stop/ });
    expect(screen.getByRole("status").textContent).toContain("sent to OpenAI");

    fireEvent.click(screen.getByRole("button", { name: /Stop/ }));
    await waitFor(() => expect(box()).toBe("My client got a cheque that bounced"));
    const [audio, language] = spy.mock.calls[0];
    expect(audio.type).toBe("audio/webm;codecs=opus");
    expect(language).toBe("");                                  // any language
    expect(track.stop).toHaveBeenCalled();                      // microphone released
    expect(screen.getByRole("button", { name: /Speak/ })).toBeTruthy();
  });

  it("sends the chosen language", async () => {
    const spy = vi.spyOn(api, "transcribe").mockResolvedValue({ text: "धारा 138" });
    render(<Box />);
    fireEvent.change(screen.getByLabelText("Language you speak"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Stop/ }));
    await waitFor(() => expect(box()).toBe("धारा 138"));
    expect(spy.mock.calls[0][1]).toBe("hi");
  });

  it("says when the microphone is not allowed", async () => {
    nav.mediaDevices = { getUserMedia: vi.fn().mockRejectedValue(new Error("NotAllowedError")) };
    render(<Box />);
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("Microphone not allowed");
  });

  it("shows the server's message when the text could not be made, and keeps the box", async () => {
    vi.spyOn(api, "transcribe").mockRejectedValue(new Error("Speech could not be turned into text. Try again, or type."));
    render(<Box initial="draft" />);
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Stop/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("could not be turned into text");
    expect(box()).toBe("draft");
  });

  it("stops by itself at the longest recording", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.spyOn(api, "transcribe").mockResolvedValue({ text: "long" });
    render(<Box />);
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    await screen.findByRole("button", { name: /Stop/ });
    await act(async () => { vi.advanceTimersByTime(MAX_RECORDING_SECONDS * 1000); });
    await waitFor(() => expect(box()).toBe("long"));
  });

  it("joins words with one space and keeps the length limit", () => {
    expect(appendSpoken("", " hello ", 100)).toBe("hello");
    expect(appendSpoken("Section 138.\n", "next", 100)).toBe("Section 138.\nnext");
    expect(appendSpoken("abc", "defgh", 6)).toBe("abc de");
    expect(appendSpoken("abc", "  ", 100)).toBe("abc");
  });
});
