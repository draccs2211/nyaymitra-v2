import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { appendSpoken, VoiceInput } from "../components/VoiceInput";

type Handler = ((e: unknown) => void) | null;

class FakeRecognition {
  static last: FakeRecognition | null = null;
  lang = "";
  continuous = false;
  interimResults = false;
  onresult: Handler = null;
  onerror: Handler = null;
  onend: (() => void) | null = null;
  started = false;
  constructor() { FakeRecognition.last = this; }
  start() { this.started = true; }
  stop() { this.onend?.(); }
  abort() { this.onend?.(); }
  say(text: string, isFinal: boolean) {
    this.onresult?.({ resultIndex: 0, results: [{ isFinal, 0: { transcript: text } }] });
  }
}

function Box({ initial = "" }: { initial?: string }) {
  const [q, setQ] = useState(initial);
  return (
    <>
      <textarea aria-label="question" value={q} onChange={(e) => setQ(e.target.value)} />
      <VoiceInput onText={setQ} maxLength={4000} />
    </>
  );
}

const w = window as unknown as { webkitSpeechRecognition?: unknown };

describe("Speak instead of typing (browser speech recognition)", () => {
  afterEach(() => { delete w.webkitSpeechRecognition; FakeRecognition.last = null; });

  it("is not shown where the browser has no speech recognition", () => {
    render(<Box />);
    expect(screen.queryByRole("button", { name: /Speak/ })).toBeNull();
  });

  it("puts the spoken words in the box, says where the audio goes, and does not ask by itself", () => {
    w.webkitSpeechRecognition = FakeRecognition;
    render(<Box initial="My client" />);
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    const rec = FakeRecognition.last!;
    expect(rec.started && rec.continuous && rec.interimResults).toBe(true);
    expect(rec.lang).toBe("en-IN");
    expect(screen.getByRole("status").textContent).toContain("Google in Chrome, Microsoft in Edge");

    act(() => rec.say("got a cheque", false));
    expect(screen.getByRole("status").textContent).toContain("got a cheque");      // not final: shown, not typed
    expect((screen.getByLabelText("question") as HTMLTextAreaElement).value).toBe("My client");

    act(() => rec.say("got a cheque that bounced", true));
    expect((screen.getByLabelText("question") as HTMLTextAreaElement).value).toBe("My client got a cheque that bounced");

    fireEvent.click(screen.getByRole("button", { name: /Stop/ }));
    expect(screen.getByRole("button", { name: /Speak/ })).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("listens in Hindi when chosen", () => {
    w.webkitSpeechRecognition = FakeRecognition;
    render(<Box />);
    fireEvent.change(screen.getByLabelText("Language you speak"), { target: { value: "hi-IN" } });
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    expect(FakeRecognition.last!.lang).toBe("hi-IN");
  });

  it("says when the microphone is not allowed", () => {
    w.webkitSpeechRecognition = FakeRecognition;
    render(<Box />);
    fireEvent.click(screen.getByRole("button", { name: /Speak/ }));
    act(() => FakeRecognition.last!.onerror?.({ error: "not-allowed" }));
    expect(screen.getByRole("alert").textContent).toContain("Microphone not allowed");
  });

  it("joins words with one space and keeps the length limit", () => {
    expect(appendSpoken("", " hello ", 100)).toBe("hello");
    expect(appendSpoken("Section 138.\n", "next", 100)).toBe("Section 138.\nnext");
    expect(appendSpoken("abc", "defgh", 6)).toBe("abc de");
    expect(appendSpoken("abc", "  ", 100)).toBe("abc");
  });
});
