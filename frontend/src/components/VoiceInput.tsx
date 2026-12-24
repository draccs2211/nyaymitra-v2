import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useI18n } from "../lib/i18n";

/*
 * Speak instead of typing. Owner's choice 2026-12-24: the browser's own speech recognition was too slow, so the
 * recording goes to /api/transcribe (OpenAI's transcription model). Press "Speak", talk, press "Stop": the words
 * are put into the box. They are never asked by themselves: the lawyer reads and corrects them first (a misheard
 * name or section number would change the answer). The audio is not stored anywhere. Shown only where the
 * browser can record (MediaRecorder + microphone access).
 */

type SpeechLang = "" | "en" | "hi";
type Phase = "idle" | "recording" | "transcribing";

/** Longest recording, so one press cannot run for ever (a minute of speech is ~0.25 MB). */
export const MAX_RECORDING_SECONDS = 120;

export function canRecord(): boolean {
  return typeof window !== "undefined" && typeof window.MediaRecorder !== "undefined"
    && !!navigator.mediaDevices?.getUserMedia;
}

/** Joins spoken words to what is already typed, with one space between them. */
export function appendSpoken(current: string, spoken: string, maxLength: number): string {
  const words = spoken.trim();
  if (!words) return current;
  const gap = current && !/\s$/.test(current) ? " " : "";
  return (current + gap + words).slice(0, maxLength);
}

export function VoiceInput({ onText, disabled, maxLength }: {
  onText: (update: (current: string) => string) => void;
  disabled?: boolean;
  maxLength: number;
}) {
  const { t } = useI18n();
  const [speechLang, setSpeechLang] = useState<SpeechLang>("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState("");
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<number | null>(null);
  const cancelled = useRef(false);

  const release = () => {
    if (timer.current !== null) window.clearInterval(timer.current);
    timer.current = null;
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
  };

  useEffect(() => {
    if (phase === "recording" && seconds >= MAX_RECORDING_SECONDS) recorder.current?.stop();
  }, [phase, seconds]);

  useEffect(() => () => {
    cancelled.current = true;
    if (recorder.current?.state === "recording") recorder.current.stop();
    release();
  }, []);

  if (!canRecord()) return null;

  const stop = () => {
    if (recorder.current?.state === "recording") recorder.current.stop();
  };

  const send = async (audio: Blob) => {
    setPhase("transcribing");
    try {
      const { text } = await api.transcribe(audio, speechLang);
      if (!cancelled.current) {
        if (text.trim()) onText((current) => appendSpoken(current, text, maxLength));
        else setError(t.voiceNothing);
      }
    } catch (e) {
      if (!cancelled.current) setError(e instanceof Error && e.message ? e.message : t.voiceFailed);
    } finally {
      if (!cancelled.current) setPhase("idle");
    }
  };

  const start = async () => {
    setError("");
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setError(t.voiceDenied);
      return;
    }
    const chunks: Blob[] = [];
    const rec = new MediaRecorder(stream.current);
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = () => {
      release();
      recorder.current = null;
      const audio = new Blob(chunks, { type: rec.mimeType || chunks[0]?.type || "audio/webm" });
      if (!cancelled.current && audio.size) void send(audio);
      else if (!cancelled.current) setPhase("idle");
    };
    recorder.current = rec;
    rec.start();
    setSeconds(0);
    setPhase("recording");
    timer.current = window.setInterval(() => setSeconds((s) => s + 1), 1000);
  };

  const recording = phase === "recording";
  const busy = phase === "transcribing";
  return (
    <span className="voice">
      <button type="button" className={`btn-secondary btn-compact btn-voice${recording ? " btn-voice-on" : ""}`}
        aria-pressed={recording} title={t.voiceNotice} disabled={busy || (disabled && !recording)}
        onClick={recording ? stop : () => void start()}>
        <MicIcon />{recording ? `${t.voiceStop} ${seconds}s` : busy ? t.voiceWriting : t.voiceStart}
      </button>
      <label className="sr-only" htmlFor="voice-lang">{t.voiceLanguage}</label>
      <select id="voice-lang" className="voice-lang" value={speechLang} disabled={recording || busy}
        onChange={(e) => setSpeechLang(e.target.value as SpeechLang)}>
        <option value="">{t.voiceAuto}</option>
        <option value="en">English</option>
        <option value="hi">हिन्दी</option>
      </select>
      {(recording || busy) && (
        <span className="voice-status muted small" role="status">{recording ? t.voiceNotice : t.voiceWriting}</span>
      )}
      {error && <span className="voice-status small voice-error" role="alert">{error}</span>}
    </span>
  );
}

function MicIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  );
}
