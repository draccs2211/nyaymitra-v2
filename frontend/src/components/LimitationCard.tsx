import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  api, type LimitationArticle, type LimitationDeadline, type LimitationInfo, type LimitationSuggestion,
} from "../lib/api";
import { daysUntil, fmtDate } from "../lib/format";
import { useI18n } from "../lib/i18n";

// The Schedule's Articles are the same for every case: fetched once per page load and shared by every card.
let infoRequest: Promise<LimitationInfo> | null = null;

export function limitationInfoOnce(): Promise<LimitationInfo> {
  if (!infoRequest) {
    infoRequest = api.limitationInfo().catch((e) => {
      infoRequest = null;   // a failed fetch is tried again next time
      throw e;
    });
  }
  return infoRequest;
}

/** Tests only: forget the shared Articles list. */
export function resetLimitationInfoCache() {
  infoRequest = null;
}

/** "12 days left" / "last day today" / "date passed" */
export function DaysLeft({ lastDate }: { lastDate: string }) {
  const { t } = useI18n();
  const n = daysUntil(lastDate);
  return n < 0 ? <span className="chip chip-muted">{t.datePassed}</span>
    : <span className={`chip ${n <= 30 ? "chip-amber" : ""}`}>{t.daysLeft(n)}</span>;
}

function ArticleDetails({ a }: { a: LimitationArticle }) {
  const { t } = useI18n();
  return (
    <div className="small stack-tight">
      <span>{a.description}</span>
      <span><strong>{t.period}:</strong> {a.period_text}</span>
      <span><strong>{t.runsFrom}:</strong> {a.time_from}</span>
    </div>
  );
}

function AddDeadline({ caseId, info, onSaved, onCancel }: {
  caseId: string; info: LimitationInfo; onSaved: (d: LimitationDeadline[]) => void; onCancel: () => void;
}) {
  const { t } = useI18n();
  const [proceeding, setProceeding] = useState("");
  const [suggestions, setSuggestions] = useState<LimitationSuggestion[] | null>(null);
  const [specialLaw, setSpecialLaw] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  const [article, setArticle] = useState("");
  const [periodIndex, setPeriodIndex] = useState(0);
  const [startDate, setStartDate] = useState("");
  const [startNote, setStartNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const chosen = info.articles.find((a) => a.number === article);

  const pick = (number: string, s?: LimitationSuggestion) => {
    setArticle(number);
    setPeriodIndex(0);
    const ev = s?.start_event;
    if (ev) {
      if (ev.date.length === 10) setStartDate(ev.date);
      setStartNote(ev.text);
    }
  };

  const suggest = async () => {
    setSuggesting(true);
    setError("");
    try {
      const r = await api.suggestArticles(caseId, proceeding.trim());
      setSuggestions(r.suggestions);
      setSpecialLaw(r.special_law);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSuggesting(false);
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api.addDeadline(caseId, { proceeding: proceeding.trim(), article, period_index: periodIndex,
        start_date: startDate, start_note: startNote.trim() });
      onSaved(r.deadlines);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="facts-proposal stack" onSubmit={(e) => void submit(e)} aria-label={t.addDeadline}>
      <label className="stack-tight">
        <span className="label-strong small">{t.proceeding}</span>
        <input type="text" value={proceeding} required maxLength={300} placeholder={t.proceedingPlaceholder}
          onChange={(e) => setProceeding(e.target.value)} />
      </label>
      <div>
        <button type="button" className="btn-secondary" disabled={suggesting || !proceeding.trim()}
          onClick={() => void suggest()}>
          {suggesting ? t.suggesting : t.suggestArticles}
        </button>
      </div>
      {error && <p className="alert alert-danger" role="alert">{error}</p>}
      {specialLaw && <p className="alert alert-warn small">{t.specialLaw(info.s29_title)}</p>}
      {suggestions && suggestions.length === 0 && <p className="muted small">{t.noSuggestions}</p>}
      {suggestions && suggestions.length > 0 && (
        <fieldset className="stack">
          {suggestions.map((s) => (
            <label key={s.article.number} className="suggestion">
              <input type="radio" name="article" checked={article === s.article.number}
                onChange={() => pick(s.article.number, s)} />
              <span className="stack-tight">
                <strong>{t.articleLabel(s.article.number)}</strong>
                <ArticleDetails a={s.article} />
                {s.why && <span className="small"><em>{t.aiReason}:</em> {s.why}</span>}
                {s.start_event && (
                  <span className="small"><em>{t.possibleStart}:</em> {s.start_event.date} — {s.start_event.text}</span>
                )}
              </span>
            </label>
          ))}
        </fieldset>
      )}
      <label className="stack-tight">
        <span className="label-strong small">{t.chooseArticle}</span>
        <select value={article} required onChange={(e) => pick(e.target.value)}>
          <option value="">—</option>
          {info.articles.map((a) => (
            <option key={a.number} value={a.number}>
              {t.articleLabel(a.number)} — {a.title.length > 90 ? `${a.title.slice(0, 90)}…` : a.title} ({a.period_text})
            </option>
          ))}
        </select>
      </label>
      {chosen && !suggestions?.some((s) => s.article.number === chosen.number) && <ArticleDetails a={chosen} />}
      {chosen && chosen.periods.length > 1 && (
        <label className="stack-tight">
          <span className="label-strong small">{t.period}</span>
          <select value={periodIndex} onChange={(e) => setPeriodIndex(Number(e.target.value))}>
            {chosen.periods.map((p, i) => <option key={i} value={i}>{i + 1}. {p.text}</option>)}
          </select>
        </label>
      )}
      <div className="inline wrap">
        <label className="small">
          {t.startDate}{" "}
          <input type="date" value={startDate} required onChange={(e) => setStartDate(e.target.value)} />
        </label>
        <label className="small grow">
          {t.startNote}{" "}
          <input type="text" value={startNote} maxLength={300} placeholder={t.startNotePlaceholder}
            onChange={(e) => setStartNote(e.target.value)} />
        </label>
      </div>
      <div className="inline">
        <button type="submit" className="btn-primary" disabled={busy || !article || !startDate || !proceeding.trim()}>
          {t.countAndSave}
        </button>
        <button type="button" className="btn-link" onClick={onCancel}>{t.cancel}</button>
      </div>
    </form>
  );
}

export function LimitationCard({ caseId }: { caseId: string }) {
  const { t, lang } = useI18n();
  const [deadlines, setDeadlines] = useState<LimitationDeadline[] | null>(null);
  const [info, setInfo] = useState<LimitationInfo | null>(null);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState<string | null>(null);
  const deletingRef = useRef(false);

  const load = useCallback(async () => {
    try {
      const [d, i] = await Promise.all([api.limitation(caseId), limitationInfoOnce()]);
      setDeadlines(d.deadlines);
      setInfo(i);
    } catch (e) {
      setError((e as Error).message);
      setDeadlines((d) => d ?? []);
    }
  }, [caseId]);

  useEffect(() => { void load(); }, [load]);

  const remove = async (id: string) => {
    if (deletingRef.current || !window.confirm(t.confirmDeleteDeadline)) return;
    deletingRef.current = true;
    setDeleting(id);
    setError("");
    try {
      setDeadlines((await api.deleteDeadline(caseId, id)).deadlines);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      deletingRef.current = false;
      setDeleting(null);
    }
  };

  const day = (iso: string) => fmtDate(iso, lang, false);

  return (
    <section className="card stack" aria-labelledby="limitation-h">
      <div className="row-between wrap">
        <h2 id="limitation-h" className="h-serif h-card">{t.limitation}</h2>
        {!adding && info && (
          <button type="button" className="btn-secondary" onClick={() => setAdding(true)}>{t.addDeadline}</button>
        )}
      </div>
      {info && <p className="muted small">{t.limitationHint(info.s12_title, info.s29_title)}</p>}
      {error && <p className="alert alert-danger" role="alert">{error}</p>}
      {adding && info && (
        <AddDeadline caseId={caseId} info={info} onCancel={() => setAdding(false)}
          onSaved={(d) => { setDeadlines(d); setAdding(false); }} />
      )}
      {deadlines === null ? <p className="muted" style={{ minHeight: "4.5rem" }} aria-busy="true">{t.loading}</p> : deadlines.length === 0 ? (
        <p className="muted">{t.noDeadlines}</p>
      ) : (
        <ul className="doc-list">
          {deadlines.map((d) => (
            <li key={d.id} className="stack-tight">
              <div className="row-between wrap">
                <span className="queue-title">{d.proceeding}</span>
                <DaysLeft lastDate={d.last_date} />
              </div>
              <span className="small">
                {t.articleLabel(d.article)} · {d.period_text} · {t.startedOn}: {day(d.start_date)}
                {d.start_note && <> ({d.start_note})</>}
              </span>
              <span><strong>{t.lastDate}:</strong> {day(d.last_date)}</span>
              {info && (
                <details className="small">
                  <summary>{t.checkBefore}</summary>
                  <ul>{info.check_sections.map((s) => <li key={s.section}>s.{s.section} — {s.title}</li>)}</ul>
                </details>
              )}
              <div>
                <button type="button" className="btn-link btn-link-danger small" disabled={deleting !== null}
                  onClick={() => void remove(d.id)}>
                  {t.deleteFile}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
