import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useI18n } from "../lib/i18n";

/*
 * Speak instead of typing. Owner's choices 2026-12-24: the browser's own speech recognition was too slow, so the
 * audio goes to /api/transcribe (OpenAI's transcription model); and the words should appear while the lawyer is
 * still speaking. So the recording is cut at every pause (voice activity measured in the browser): each phrase is
 * sent as soon as the lawyer pauses and its words are added to the box, in order, while recording goes on. Parts
 * with no speech are never sent. The words are never asked by themselves: the lawyer reads and corrects them first
 * (a misheard name or section number would change the answer). The audio is not stored anywhere.
 * Without the Web Audio API the whole recording is sent at Stop. Shown only where the browser can record.
 */

type SpeechLang = "" | "en" | "hi";
type Phase = "idle" | "recording" | "finishing";

/** Longest recording, so one press cannot run for ever (a minute of speech is ~0.25 MB). */
export const MAX_RECORDING_SECONDS = 300;
/** A pause this long ends a phrase. */
export const PAUSE_MS = 700;
/** A phrase is cut after this long even without a pause. */
export const MAX_PHRASE_MS = 15000;
/** Shorter sounds (a cough, a click) are not sent. */
export const MIN_SPEECH_MS = 300;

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

/** Voice activity: is this loudness speech? The threshold follows the room's noise floor. */
export class VoiceActivity {
  private floor = 0.01;
  speechMs = 0;
  silentMs = 0;
  phraseMs = 0;

  /** One measurement (RMS 0..1) every `ms`; returns "cut" when the phrase should be sent now. */
  step(rms: number, ms: number): "speaking" | "silent" | "cut" {
    const loud = rms > Math.max(0.02, this.floor * 3);
    if (!loud) this.floor = this.floor * 0.95 + rms * 0.05;
    this.phraseMs += ms;
    if (loud) { this.speechMs += ms; this.silentMs = 0; } else { this.silentMs += ms; }
    const spoke = this.speechMs >= MIN_SPEECH_MS;
    if (spoke && (this.silentMs >= PAUSE_MS || this.phraseMs >= MAX_PHRASE_MS)) return "cut";
    return loud ? "speaking" : "silent";
  }

  /** Start a new phrase; says whether the one that ended had speech worth sending. */
  reset(): boolean {
    const spoke = this.speechMs >= MIN_SPEECH_MS;
    this.speechMs = 0; this.silentMs = 0; this.phraseMs = 0;
    return spoke;
  }
}

/** Puts phrase texts into the box in the order they were spoken, whatever order the answers come in. */
export class PhraseOrder {
  private next = 0;
  private sent = 0;
  private done = new Map<number, string>();

  take(): number { return this.sent++; }

  /** Records phrase n's text; returns the texts that can now be added, in order. */
  finish(n: number, text: string): string[] {
    this.done.set(n, text);
    const ready: string[] = [];
    while (this.done.has(this.next)) {
      ready.push(this.done.get(this.next)!);
      this.done.delete(this.next++);
    }
    return ready;
  }

  pending(): number { return this.sent - this.next; }

  /** Phrases sent so far. */
  count(): number { return this.sent; }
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
  const [hearing, setHearing] = useState(false);
  const [waiting, setWaiting] = useState(0);
  const [error, setError] = useState("");

  const live = useRef(false);                       // false after unmount: no state updates
  const recording = useRef(false);
  const stream = useRef<MediaStream | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const audioCtx = useRef<AudioContext | null>(null);
  const timers = useRef<number[]>([]);
  const order = useRef(new PhraseOrder());
  const vad = useRef(new VoiceActivity());
  const lang = useRef<SpeechLang>("");
  const phraseHadSpeech = useRef(false);            // the phrase being stopped is worth sending

  const release = () => {
    timers.current.forEach((id) => window.clearInterval(id));
    timers.current = [];
    void audioCtx.current?.close().catch(() => undefined);
    audioCtx.current = null;
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
  };

  useEffect(() => {
    live.current = true;                            // (React runs effects twice in development)
    return () => {
      live.current = false;
      recording.current = false;
      if (recorder.current?.state === "recording") recorder.current.stop();
      release();
    };
  }, []);

  useEffect(() => {
    if (phase === "recording" && seconds >= MAX_RECORDING_SECONDS) stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, seconds]);

  useEffect(() => { if (disabled && recording.current) stop(); }, [disabled]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!canRecord()) return null;

  const settle = () => {
    if (!live.current) return;
    setWaiting(order.current.pending());
    if (!recording.current && order.current.pending() === 0) setPhase("idle");
  };

  const sendPhrase = async (audio: Blob) => {
    const n = order.current.take();
    setWaiting(order.current.pending());
    let text = "";
    try {
      text = (await api.transcribe(audio, lang.current)).text;
    } catch (e) {
      if (live.current) setError(e instanceof Error && e.message ? e.message : t.voiceFailed);
    }
    for (const words of order.current.finish(n, text)) {
      if (live.current && words.trim()) onText((current) => appendSpoken(current, words, maxLength));
    }
    settle();
  };

  /** Records one phrase; when it stops, sends it if it had speech and starts the next while still recording. */
  const recordPhrase = () => {
    if (!stream.current) return;
    const chunks: Blob[] = [];
    const rec = new MediaRecorder(stream.current);
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = () => {
      const audio = new Blob(chunks, { type: rec.mimeType || chunks[0]?.type || "audio/webm" });
      if (audio.size && phraseHadSpeech.current && live.current) void sendPhrase(audio);
      phraseHadSpeech.current = false;
      if (recording.current && live.current) recordPhrase();
      else { recorder.current = null; release(); settle(); }
    };
    recorder.current = rec;
    rec.start();
  };

  const start = async () => {
    setError("");
    lang.current = speechLang;
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      });
    } catch {
      setError(t.voiceDenied);
      return;
    }
    if (!live.current) { release(); return; }
    recording.current = true;
    order.current = new PhraseOrder();
    vad.current = new VoiceActivity();
    phraseHadSpeech.current = false;
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (Ctx) {
      // cut at pauses: measure loudness every 100 ms
      const ctx = new Ctx();
      audioCtx.current = ctx;
      void ctx.resume().catch(() => undefined);    // Chrome may start it suspended (no loudness, no pauses)
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      ctx.createMediaStreamSource(stream.current).connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      timers.current.push(window.setInterval(() => {
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (const v of buf) sum += v * v;
        const state = vad.current.step(Math.sqrt(sum / buf.length), 100);
        setHearing(state === "speaking");
        if (state === "cut" && recorder.current?.state === "recording") {
          phraseHadSpeech.current = vad.current.reset();
          recorder.current.stop();                 // onstop sends it and starts the next phrase
        }
      }, 100));
    }
    // without the Web Audio API there are no pauses to cut at: the whole recording is sent at Stop
    recordPhrase();
    setSeconds(0);
    setPhase("recording");
    timers.current.push(window.setInterval(() => setSeconds((s) => s + 1), 1000));
  };

  function stop() {
    if (!recording.current) return;
    recording.current = false;
    setHearing(false);
    setPhase("finishing");
    if (recorder.current?.state === "recording") {
      // the last phrase: sent if it had speech; always when pauses are not measured, and when nothing was sent
      // yet (a quiet microphone or a suspended audio context must not lose the whole recording)
      const spoke = vad.current.reset();
      phraseHadSpeech.current = !audioCtx.current || spoke || order.current.count() === 0;
      recorder.current.stop();
    } else {
      release();
      settle();
    }
  }

  const isRecording = phase === "recording";
  const finishing = phase === "finishing";
  return (
    <span className="voice">
      <button type="button" className={`btn-secondary btn-compact btn-voice${isRecording ? " btn-voice-on" : ""}`}
        aria-pressed={isRecording} title={t.voiceNotice} disabled={finishing || (disabled && !isRecording)}
        onClick={isRecording ? stop : () => void start()}>
        <MicIcon />{isRecording ? `${t.voiceStop} ${seconds}s` : finishing ? t.voiceWriting : t.voiceStart}
      </button>
      <label className="sr-only" htmlFor="voice-lang">{t.voiceLanguage}</label>
      <select id="voice-lang" className="voice-lang" value={speechLang} disabled={isRecording || finishing}
        onChange={(e) => setSpeechLang(e.target.value as SpeechLang)}>
        <option value="">{t.voiceAuto}</option>
        <option value="en">English</option>
        <option value="hi">हिन्दी</option>
      </select>
      {(isRecording || finishing) && (
        <span className="voice-status muted small" role="status">
          {isRecording && <span className={`voice-dot${hearing ? " voice-dot-on" : ""}`} aria-hidden="true" />}
          {isRecording ? t.voiceNotice : t.voiceWriting}
          {waiting > 0 && <> · {t.voiceWritingCount(waiting)}</>}
        </span>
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
