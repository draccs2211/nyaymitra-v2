import { useEffect, useRef, useState } from "react";
import { useI18n } from "../lib/i18n";

/*
 * Speak instead of typing (owner's choice 2026-12-24: the browser's own speech recognition, free, no
 * package). Chrome sends the audio to Google's speech service and Edge to Microsoft's: the notice says so
 * while it listens, and the Privacy Policy draft lists it. The words only go into the box: the lawyer reads
 * and corrects them and asks as usual (a misheard name or section number would change the answer).
 * Shown only where the browser has the Web Speech API (not in Firefox).
 */

type SpeechLang = "en-IN" | "hi-IN";

interface RecognitionResult { isFinal: boolean; 0: { transcript: string } }
interface RecognitionEvent { resultIndex: number; results: ArrayLike<RecognitionResult> }
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}
type RecognitionCtor = new () => Recognition;

export function speechRecognition(): RecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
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
  const { t, lang } = useI18n();
  const [speechLang, setSpeechLang] = useState<SpeechLang>(lang === "hi" ? "hi-IN" : "en-IN");
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState("");
  const rec = useRef<Recognition | null>(null);

  useEffect(() => () => rec.current?.abort(), []);
  useEffect(() => { if (disabled) rec.current?.stop(); }, [disabled]);

  const Ctor = speechRecognition();
  if (!Ctor) return null;

  const start = () => {
    setError("");
    const r = new Ctor();
    r.lang = speechLang;
    r.continuous = true;
    r.interimResults = true;
    r.onresult = (e) => {
      let pending = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        if (res.isFinal) {
          const words = res[0].transcript;
          onText((current) => appendSpoken(current, words, maxLength));
        } else {
          pending += res[0].transcript;
        }
      }
      setInterim(pending);
    };
    r.onerror = (e) => {
      setError(e.error === "not-allowed" || e.error === "service-not-allowed" ? t.voiceDenied
        : e.error === "no-speech" || e.error === "aborted" ? "" : t.voiceFailed);
    };
    r.onend = () => { setListening(false); setInterim(""); rec.current = null; };
    rec.current = r;
    try {
      r.start();
      setListening(true);
    } catch {
      setError(t.voiceFailed);
      rec.current = null;
    }
  };

  const stop = () => rec.current?.stop();

  return (
    <span className="voice">
      <button type="button" className={`btn-secondary btn-compact btn-voice${listening ? " btn-voice-on" : ""}`}
        aria-pressed={listening} title={t.voiceNotice} disabled={disabled && !listening}
        onClick={listening ? stop : start}>
        <MicIcon />{listening ? t.voiceStop : t.voiceStart}
      </button>
      <label className="sr-only" htmlFor="voice-lang">{t.voiceLanguage}</label>
      <select id="voice-lang" className="voice-lang" value={speechLang} disabled={listening}
        onChange={(e) => setSpeechLang(e.target.value as SpeechLang)}>
        <option value="en-IN">English</option>
        <option value="hi-IN">हिन्दी</option>
      </select>
      {listening && (
        <span className="voice-status muted small" role="status">
          {t.voiceNotice}{interim && <> · <em>{interim}</em></>}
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
