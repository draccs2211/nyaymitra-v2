import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode, useState } from "react";
import { vi } from "vitest";
import { appendSpoken, MAX_RECORDING_SECONDS, PhraseOrder, VoiceActivity, VoiceInput } from "../components/VoiceInput";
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

// Web Audio stand-in: `level` is the loudness the analyser reports
let level = 0;
class FakeAudioContext {
  resume() { return Promise.resolve(); }
  close() { return Promise.resolve(); }
  createAnalyser() {
    return { fftSize: 1024, connect() {}, getFloatTimeDomainData(buf: Float32Array) { buf.fill(level); } };
  }
  createMediaStreamSource() { return { connect() {} }; }
}
const wa = window as unknown as { AudioContext?: unknown };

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

  it("records, sends the audio on Stop and puts the words in the box without asking (StrictMode)", async () => {
    // StrictMode runs effects twice: the first version never sent the audio there (owner's test 2026-12-24)
    const spy = vi.spyOn(api, "transcribe").mockResolvedValue({ text: "got a cheque that bounced" });
    render(<StrictMode><Box initial="My client" /></StrictMode>);
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    await screen.findByRole("button", { name: /Stop/ });
    expect(screen.getByRole("status").textContent).toContain("sent to OpenAI");
    expect(spy).not.toHaveBeenCalled();                         // no Web Audio in jsdom: sent at Stop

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

  it("writes each phrase into the box when the speaker pauses, while still listening", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    wa.AudioContext = FakeAudioContext;
    const said = ["My client's cheque bounced.", "What can he do?"];
    const spy = vi.spyOn(api, "transcribe").mockImplementation(async () => ({ text: said.shift() ?? "" }));
    try {
      render(<StrictMode><Box /></StrictMode>);
      fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
      await screen.findByRole("button", { name: /Stop/ });
      level = 0.2;                                               // speaking for a second
      await act(async () => { vi.advanceTimersByTime(1000); });
      level = 0;                                                 // pause
      await act(async () => { vi.advanceTimersByTime(900); });
      await waitFor(() => expect(box()).toBe("My client's cheque bounced."));
      expect(screen.getByRole("button", { name: /Stop/ })).toBeTruthy();   // still recording

      await act(async () => { vi.advanceTimersByTime(3000); });  // silence only: nothing is sent
      expect(spy).toHaveBeenCalledTimes(1);

      level = 0.2;
      await act(async () => { vi.advanceTimersByTime(800); });
      fireEvent.click(screen.getByRole("button", { name: /Stop/ }));       // the last phrase, sent at Stop
      await waitFor(() => expect(box()).toBe("My client's cheque bounced. What can he do?"));
      expect(spy).toHaveBeenCalledTimes(2);
      await screen.findByRole("button", { name: /Speak/ });
    } finally {
      delete wa.AudioContext;
      level = 0;
    }
  });

  it("sends the recording at Stop when no speech was measured (quiet microphone)", async () => {
    wa.AudioContext = FakeAudioContext;
    const spy = vi.spyOn(api, "transcribe").mockResolvedValue({ text: "quiet words" });
    try {
      render(<Box />);
      fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
      fireEvent.click(await screen.findByRole("button", { name: /Stop/ }));
      await waitFor(() => expect(box()).toBe("quiet words"));
      expect(spy).toHaveBeenCalledTimes(1);
    } finally {
      delete wa.AudioContext;
    }
  });

  it("voice activity cuts after a pause, ignores clicks, and orders phrases", () => {
    const v = new VoiceActivity();
    for (let i = 0; i < 2; i++) v.step(0.3, 100);                // 200 ms: a click
    let state = "";
    for (let i = 0; i < 10; i++) state = v.step(0, 100);
    expect(state).toBe("silent");                                // too short to send
    expect(v.reset()).toBe(false);
    for (let i = 0; i < 5; i++) v.step(0.3, 100);
    const states = Array.from({ length: 7 }, () => v.step(0, 100));
    expect(states[6]).toBe("cut");
    expect(v.reset()).toBe(true);

    const o = new PhraseOrder();
    const a = o.take(), b = o.take();
    expect(o.finish(b, "second")).toEqual([]);                   // waits for the first
    expect(o.finish(a, "first")).toEqual(["first", "second"]);
    expect(o.pending()).toBe(0);
  });

  it("joins words with one space and keeps the length limit", () => {
    expect(appendSpoken("", " hello ", 100)).toBe("hello");
    expect(appendSpoken("Section 138.\n", "next", 100)).toBe("Section 138.\nnext");
    expect(appendSpoken("abc", "defgh", 6)).toBe("abc de");
    expect(appendSpoken("abc", "  ", 100)).toBe("abc");
  });
});
