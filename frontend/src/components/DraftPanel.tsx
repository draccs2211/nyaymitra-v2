import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { blanks, fill, segments } from "../lib/draft";
import { useI18n } from "../lib/i18n";

interface Props {
  english: string | null;
  hindi: string | null;
  /** Fill-in fields for blanks; off where the draft is read-only (e.g. a decided review). */
  editable?: boolean;
  footer?: ReactNode;
  /** Copy button; defaults to `editable`. */
  copyable?: boolean;
  /** Heading; defaults to "Draft". */
  title?: string;
  /** Extra buttons for the language tab being shown (e.g. downloads). */
  actions?: (lang: "en" | "hi", text: string) => ReactNode;
  /** Shows "Save filled draft": stores both languages with the blanks filled so far. */
  onSave?: (english: string | null, hindi: string | null) => Promise<void>;
  /** Called with the filled text of both languages whenever a blank changes. */
  onChange?: (english: string | null, hindi: string | null) => void;
}

export function DraftPanel({ english, hindi, editable = true, footer, copyable = editable, title, actions, onSave, onChange }: Props) {
  const { t } = useI18n();
  const [tab, setTab] = useState<"en" | "hi">(english ? "en" : "hi");
  const [values, setValues] = useState<Record<string, string>>({});
  const [copied, setCopied] = useState(false);
  const [saveState, setSaveState] = useState<"" | "saving" | "saved" | "error">("");
  const [saveError, setSaveError] = useState("");
  const filled = (s: string | null) => (s === null ? null : fill(s, values));
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  useEffect(() => {
    onChangeRef.current?.(english === null ? null : fill(english, values), hindi === null ? null : fill(hindi, values));
  }, [values, english, hindi]);

  const setValue = (label: string, v: string) => {
    setValues({ ...values, [label]: v });
    if (saveState === "saved") setSaveState("");
  };

  const save = async () => {
    if (!onSave) return;
    setSaveState("saving");
    setSaveError("");
    try {
      await onSave(filled(english), filled(hindi));
      setSaveState("saved");
    } catch (err) {
      setSaveState("error");
      setSaveError((err as Error).message);
    }
  };
  const text = (tab === "en" ? english : hindi) ?? "";
  const labels = useMemo(() => blanks(text), [text]);
  const left = labels.filter((l) => !values[l]?.trim()).length;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(fill(text, values));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard blocked: user can still select the text */
    }
  };

  return (
    <section className="card draft">
      <div className="row-between">
        <h2 className="h-serif h-small">{title ?? t.draft}</h2>
        {english && hindi && (
          <div className="tabs" role="tablist" aria-label={t.draftLang}>
            <button type="button" role="tab" aria-selected={tab === "en"} onClick={() => setTab("en")}>English</button>
            <button type="button" role="tab" lang="hi" aria-selected={tab === "hi"} onClick={() => setTab("hi")}>हिंदी</button>
          </div>
        )}
      </div>

      <div className="draft-text" lang={tab === "hi" ? "hi" : "en"}>
        {segments(text, values).map((s, i) =>
          s.blank === null ? <span key={i}>{s.text}</span>
            : s.filled ? <mark key={i} className="blank-filled">{s.text}</mark>
              : <mark key={i} className="blank">{s.text}</mark>,
        )}
      </div>

      {editable && labels.length > 0 && (
        <fieldset className="blanks">
          <legend>{left ? t.blanksLeft(left) : t.allFilled}</legend>
          {labels.map((label, i) => (
            <div key={label} className="field">
              <label htmlFor={`blank-${tab}-${i}`}>{label}</label>
              <input id={`blank-${tab}-${i}`} value={values[label] ?? ""}
                onChange={(e) => setValue(label, e.target.value)} />
            </div>
          ))}
        </fieldset>
      )}

      {(editable || copyable) && (
        <div className="inline">
          {editable && onSave && (
            <button type="button" className="btn-primary" disabled={saveState === "saving"} onClick={() => void save()}>
              {t.saveDraft}
            </button>
          )}
          <button type="button" className="btn-secondary" onClick={() => void copy()}>
            {copied ? t.copied : t.copyDraft}
          </button>
          {actions?.(tab, fill(text, values))}
        </div>
      )}
      {saveState === "saved" && <p className="alert alert-ok small" role="status">{t.draftSaved}</p>}
      {saveState === "error" && <p className="alert alert-danger" role="alert">{saveError}</p>}
      {footer}
    </section>
  );
}
