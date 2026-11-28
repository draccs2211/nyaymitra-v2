import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AnswerView, SourcesPanel } from "../components/AnswerView";
import { DraftPanel } from "../components/DraftPanel";
import { EMPTY_FACTS, FactsPanel, toFacts } from "../components/FactsPanel";
import { Progress } from "../components/Progress";
import { api, ApiError, type CaseFacts, type CaseRow, type QueryResponse } from "../lib/api";
import { fmtDate } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { JURISDICTIONS } from "../lib/jurisdictions";

const POLL_MS = 1000;

export function Workspace() {
  const { t, lang } = useI18n();
  const [query, setQuery] = useState("");
  const [asked, setAsked] = useState("");                // the question the shown answer replies to
  const [jurisdiction, setJurisdiction] = useState("IN");
  const [cases, setCases] = useState<CaseRow[]>([]);
  const [params] = useSearchParams();
  const [caseId, setCaseId] = useState(params.get("case") ?? "");   // "Continue research" from a case page
  const [creating, setCreating] = useState(false);
  const [caseTitle, setCaseTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [result, setResult] = useState<QueryResponse | null>(null);
  const [error, setError] = useState("");
  const [facts, setFacts] = useState<CaseFacts>(EMPTY_FACTS);
  const [factsChanges, setFactsChanges] = useState<string[]>([]);
  const [factsStatus, setFactsStatus] = useState("");
  const sessionRef = useRef<string | undefined>(undefined);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    api.cases().then(setCases).catch(() => setCases([]));
  }, []);

  // A case keeps its facts sheet: show it when the case is picked. An empty case
  // keeps the current chat's facts (the server carries them over on the next question).
  useEffect(() => {
    if (!caseId) return;
    let live = true;
    api.caseFacts(caseId).then((f) => {
      if (!live) return;
      const sheet = toFacts(f);
      if (sheet.items.length || sheet.summary) {
        setFacts(sheet);
        setFactsChanges([]);
        setFactsStatus("");
      }
    }).catch(() => { /* panel keeps what it shows */ });
    return () => { live = false; };
  }, [caseId]);

  const saveFacts = async (f: CaseFacts) => {
    const savedSheet = caseId
      ? await api.saveCaseFacts(caseId, f)
      : await api.saveSessionFacts(sessionRef.current as string, f);
    // a case without a session yet: also keep the chat's copy in step
    if (caseId && sessionRef.current) await api.saveSessionFacts(sessionRef.current, f).catch(() => undefined);
    setFacts(toFacts(savedSheet));
    setFactsChanges([]);
  };

  const newMatter = async () => {
    if (sessionRef.current) await api.endSession(sessionRef.current).catch(() => undefined);
    sessionRef.current = undefined;
    setResult(null);
    setAsked("");
    setStage(null);
    setError("");
    setQuery("");
    setCaseId("");
    setFacts(EMPTY_FACTS);
    setFactsChanges([]);
    setFactsStatus("");
    inputRef.current?.focus();
  };

  const saveCase = async () => {
    if (!caseTitle.trim()) return;
    try {
      const c = await api.createCase(caseTitle.trim());
      setCases(await api.cases());
      setCaseId(c.id);
      setCreating(false);
      setCaseTitle("");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const ask = async () => {
    const q = query.trim();
    if (!q || busy) return;
    const runId = crypto.randomUUID();       // lets us poll progress while the query runs
    setBusy(true);
    setError("");
    setStage("screening");
    const timer = setInterval(() => {
      api.runProgress(runId).then((p) => setStage(p.stage)).catch(() => { /* not started yet */ });
    }, POLL_MS);
    try {
      const res = await api.query({
        query: q, jurisdiction, run_id: runId,
        case_id: caseId || undefined, session_id: sessionRef.current,
      });
      sessionRef.current = res.session_id;  // follow-up questions keep the conversation
      setResult(res);
      setAsked(q);
      setQuery("");
      setFacts(toFacts(res.case_facts));
      setFactsChanges(res.facts_changes ?? []);
      setFactsStatus(res.facts_status ?? "");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      clearInterval(timer);
      setStage(null);
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void ask();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      void ask();
    }
  };

  const pickExample = (text: string) => {
    setQuery(text);
    inputRef.current?.focus();
  };

  const inConversation = !!sessionRef.current;
  const activeCase = cases.find((c) => c.id === caseId);
  const showSide = !!result || facts.items.length > 0 || !!caseId;

  return (
    <div className="stack research">
      <header className="page-head">
        <div>
          <h1 className="h-serif h-page">{t.research}</h1>
          <p className="muted">{t.researchLead}</p>
        </div>
        <div className="inline">
          {activeCase && (
            <Link to={`/cases/${activeCase.id}`} className="case-pill" title={activeCase.title}>
              <span className="case-pill-label">{t.caseContext}</span>
              <span className="case-pill-title">{activeCase.title}</span>
            </Link>
          )}
          {(inConversation || facts.items.length > 0) && (
            <button type="button" className="btn-secondary" title={t.newMatterHint} disabled={busy}
              onClick={() => void newMatter()}>{t.newMatter}</button>
          )}
        </div>
      </header>

      <div className="workspace">
        <section className="col-main" aria-label={t.research}>
          <form className="composer" onSubmit={submit}>
            <label htmlFor="q" className="sr-only">{inConversation ? t.followUpLabel : t.askLabel}</label>
            <textarea id="q" ref={inputRef} rows={inConversation ? 2 : 4} value={query} maxLength={4000}
              placeholder={inConversation ? t.followUpPlaceholder : t.askPlaceholder}
              onChange={(e) => setQuery(e.target.value)} onKeyDown={onKeyDown} />
            <div className="composer-bar">
              <label className="pill-select">
                <span>{t.state}</span>
                <select value={jurisdiction} onChange={(e) => setJurisdiction(e.target.value)}>
                  {JURISDICTIONS.map((j) => (
                    <option key={j.code} value={j.code}>{lang === "hi" ? j.hi : j.en}</option>
                  ))}
                </select>
              </label>
              {creating ? (
                <span className="inline">
                  <label htmlFor="case-new" className="sr-only">{t.caseTitle}</label>
                  <input id="case-new" className="compact" placeholder={t.caseTitle} value={caseTitle} maxLength={300}
                    autoFocus onChange={(e) => setCaseTitle(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void saveCase(); } }} />
                  <button type="button" className="btn-secondary btn-compact" onClick={() => void saveCase()}>{t.save}</button>
                  <button type="button" className="btn-link" onClick={() => setCreating(false)}>{t.cancel}</button>
                </span>
              ) : (
                <span className="inline">
                  <label className="pill-select">
                    <span>{t.case}</span>
                    <select id="case" value={caseId} onChange={(e) => setCaseId(e.target.value)}>
                      <option value="">{t.noCase}</option>
                      {cases.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
                    </select>
                  </label>
                  <button type="button" className="btn-link small-link" onClick={() => setCreating(true)}>+ {t.newCase}</button>
                </span>
              )}
              <span className="composer-submit">
                <span className="muted small kbd-hint">{t.askShortcut}</span>
                <button type="submit" className="btn-primary btn-ask" disabled={busy || !query.trim()}>
                  {busy ? t.asking : (inConversation ? t.followUpLabel : t.ask)}
                  {!busy && <ArrowIcon />}
                </button>
              </span>
            </div>
          </form>

          {busy && (
            <section className="card working" aria-live="polite">
              <p className="label-strong">{t.workingTitle}</p>
              <Progress stage={stage} />
            </section>
          )}
          {error && <p className="alert alert-danger" role="alert">{error}</p>}

          {result ? (
            <AnswerView result={result} question={asked} />
          ) : !busy && (
            <StartPanel cases={cases} onExample={pickExample}
              onContinue={(id) => { setCaseId(id); inputRef.current?.focus(); }} />
          )}
        </section>

        {showSide && (
          <aside className="col-side" aria-label={t.sources}>
            <FactsPanel facts={facts} changes={factsChanges} status={factsStatus}
              onSave={caseId || inConversation ? saveFacts : undefined} />
            {result && <SourcesPanel result={result} />}
            {result?.has_document && (
              <DraftPanel
                key={result.run_id ?? ""}
                english={result.document_english}
                hindi={result.document_hindi}
                onSave={result.approval_status === "pending" && result.run_id ? async (en, hi) => {
                  await api.saveDraft(result.run_id as string, {
                    document_english: en ?? undefined, document_hindi: hi ?? undefined,
                  });
                } : undefined}
                footer={result.approval_status !== "not_required" && (
                  <p className={`status status-${result.approval_status}`}>{t.approval[result.approval_status]}</p>
                )}
              />
            )}
          </aside>
        )}
      </div>
    </div>
  );
}

function StartPanel({ cases: list, onExample, onContinue }: {
  cases: CaseRow[]; onExample: (q: string) => void; onContinue: (id: string) => void;
}) {
  const { t, lang } = useI18n();
  const recent = list.filter((c) => c.status === "active").slice(0, 3);
  return (
    <section className="start" aria-labelledby="start-h">
      <h2 id="start-h" className="h-serif start-title">{t.startTitle}</h2>

      <div className="stack">
        <p className="eyebrow">{t.examplesTitle}</p>
        <div className="examples">
          {t.examples.map((ex) => (
            <button key={ex} type="button" className="example" onClick={() => onExample(ex)}>
              <span>{ex}</span>
              <ArrowIcon />
            </button>
          ))}
        </div>
      </div>

      <div className="stack">
        <p className="eyebrow">{t.howTitle}</p>
        <ol className="how">
          {t.howSteps.map((s, i) => (
            <li key={s.title}>
              <span className="how-num" aria-hidden="true">{i + 1}</span>
              <strong>{s.title}</strong>
              <span className="muted">{s.body}</span>
            </li>
          ))}
        </ol>
      </div>

      {recent.length > 0 && (
        <div className="stack">
          <div className="row-between">
            <p className="eyebrow">{t.recentCases}</p>
            <Link to="/cases" className="small">{t.viewAllCases}</Link>
          </div>
          <ul className="recent">
            {recent.map((c) => (
              <li key={c.id}>
                <span className="recent-main">
                  <span className="queue-title">{c.title}</span>
                  <span className="muted small">{t.lastActivity}: {fmtDate(c.last_activity, lang)}</span>
                </span>
                <button type="button" className="btn-secondary btn-compact" onClick={() => onContinue(c.id)}>
                  {t.continueCase}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function ArrowIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
  );
}
