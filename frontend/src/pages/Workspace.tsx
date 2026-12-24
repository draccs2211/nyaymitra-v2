import { useEffect, useRef, useState, type ClipboardEvent, type DragEvent, type FormEvent, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AnswerView, SourcesPanel } from "../components/AnswerView";
import { AttachmentList, FILE_ACCEPT, useAttachments } from "../components/Attachments";
import { DraftPanel } from "../components/DraftPanel";
import { VoiceInput } from "../components/VoiceInput";
import { EMPTY_FACTS, FactsPanel, toFacts } from "../components/FactsPanel";
import { Progress, stageIndex } from "../components/Progress";
import { api, ApiError, NetworkError, type CaseFacts, type CaseRow, type QueryResponse } from "../lib/api";
import { fmtDate } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { JURISDICTIONS } from "../lib/jurisdictions";
import { loadWorkspace, saveWorkspace } from "../lib/workspaceStore";

const POLL_MS = 1000;

/** Phones and tablets have no Shift+Enter: there Enter stays a new line and the button sends. */
const touchKeyboard = () => typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;

export function Workspace() {
  const { t, lang } = useI18n();
  const [params, setParams] = useSearchParams();
  // "Continue research" from a case page (?case=), or the matter open before a refresh / page change
  const [saved] = useState(() => loadWorkspace(params.get("case")));
  const [query, setQuery] = useState(saved.query ?? "");
  const [asked, setAsked] = useState(saved.asked ?? "");   // the question the shown answer replies to
  const [jurisdiction, setJurisdiction] = useState(saved.jurisdiction ?? "IN");
  const [cases, setCases] = useState<CaseRow[]>([]);
  const [caseId, setCaseId] = useState(saved.caseId ?? "");
  const [creating, setCreating] = useState(false);
  const [caseTitle, setCaseTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [startedAt, setStartedAt] = useState<number | undefined>(undefined);
  // the question whose request timed out or lost the connection: "Try again" sends it once more
  const [retryQ, setRetryQ] = useState("");
  const [savingCase, setSavingCase] = useState(false);
  const savingCaseRef = useRef(false);   // a second click in the same moment, before the state is drawn
  const [result, setResult] = useState<QueryResponse | null>(saved.result ?? null);
  // The latest draft stays on screen while other questions are asked, so "make it firmer" has something to point at
  const [draft, setDraft] = useState<QueryResponse | null>(saved.draft ?? (saved.result?.has_document ? saved.result : null));
  const [error, setError] = useState("");
  const [facts, setFacts] = useState<CaseFacts>(saved.facts ?? EMPTY_FACTS);
  const [factsChanges, setFactsChanges] = useState<string[]>([]);
  const [factsStatus, setFactsStatus] = useState("");
  const [dragging, setDragging] = useState(false);
  const sessionRef = useRef<string | undefined>(saved.sessionId);
  const filledDraft = useRef<{ en: string | null; hi: string | null } | null>(null);   // blanks typed but not saved yet
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const factsRef = useRef(facts);
  factsRef.current = facts;
  const shownCase = useRef(caseId);                        // the case the facts on screen belong to ("" = the chat)
  const creatingCase = useRef<Promise<string> | null>(null);

  useEffect(() => {
    api.cases().then(setCases).catch(() => setCases([]));
  }, []);

  useEffect(() => {
    saveWorkspace({ sessionId: sessionRef.current, caseId, jurisdiction, query, asked, result, draft, facts });
  }, [caseId, jurisdiction, query, asked, result, draft, facts]);

  // A case keeps its facts sheet: show it when the case is picked. When a chat without a case gets an
  // empty one, the chat's facts are saved to it at once (2026-12-15: they were only saved with the
  // next question, so a case made after the answer stayed empty).
  useEffect(() => {
    const fromChat = shownCase.current === "";
    shownCase.current = caseId;
    if (!caseId) return;
    let live = true;
    api.caseFacts(caseId).then(async (f) => {
      const sheet = toFacts(f);
      const chat = factsRef.current;
      if (!live) return;
      if (fromChat && !sheet.items.length && !sheet.summary && (chat.items.length || chat.summary)) {
        await api.saveCaseFacts(caseId, chat);
        return;
      }
      setFacts(sheet);
      setFactsChanges([]);
      setFactsStatus("");
    }).catch((e) => { if (live) setError((e as Error).message); });
    return () => { live = false; };
  }, [caseId]);

  /** Another case is another matter: its own conversation and facts. A chat without a case moves into the case. */
  const pickCase = (id: string) => {
    if (caseId && id !== caseId) {
      sessionRef.current = undefined;
      setResult(null);
      setDraft(null);
      setAsked("");
      setFacts(EMPTY_FACTS);
      setFactsChanges([]);
      setFactsStatus("");
      files.clear();
    }
    setCaseId(id);
  };

  const createCase = async (title: string) => {
    const c = await api.createCase(title);
    setCases(await api.cases().catch(() => cases));
    pickCase(c.id);
    return c.id;
  };

  // Attached files are kept on a case. The title is neutral: file names and questions are client
  // information, and titles are stored as plain text (the lawyer can rename the case).
  const files = useAttachments(caseId, () => {
    if (caseId) return Promise.resolve(caseId);
    creatingCase.current ??= createCase(t.newMatterTitle(
      new Date().toLocaleString(lang === "hi" ? "hi-IN" : "en-IN", { dateStyle: "medium", timeStyle: "short" }),
    )).finally(() => { creatingCase.current = null; });
    return creatingCase.current;
  });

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
    setDraft(null);
    setAsked("");
    setStage(null);
    setError("");
    setRetryQ("");
    setQuery("");
    setCaseId("");
    setParams({}, { replace: true });
    files.clear();
    setFacts(EMPTY_FACTS);
    setFactsChanges([]);
    setFactsStatus("");
    inputRef.current?.focus();
  };

  const saveCase = async () => {
    if (!caseTitle.trim() || savingCaseRef.current) return;   // a double click must not make two cases
    savingCaseRef.current = true;
    setSavingCase(true);
    try {
      await createCase(caseTitle.trim());
      setCreating(false);
      setCaseTitle("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      savingCaseRef.current = false;
      setSavingCase(false);
    }
  };

  const ask = async (text = query) => {
    const q = text.trim();
    if (!q || busy || files.busy) return;
    const runId = crypto.randomUUID();       // lets us poll progress while the query runs
    setBusy(true);
    setError("");
    setRetryQ("");
    setStage("screening");
    setStartedAt(Date.now());
    // One progress request at a time: the next one is sent a second after the last reply, so a slow
    // server is not sent a pile of them. A reply for an earlier stage than the one shown (an older
    // request answered late) is ignored: the stages never move backwards.
    let polling = true;
    let shown = stageIndex("screening");
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const p = await api.runProgress(runId);
        const i = stageIndex(p.stage);
        if (polling && i >= shown) {
          shown = i;
          setStage(p.stage);
        }
      } catch { /* not started yet */ }
      if (polling) timer = setTimeout(() => void poll(), POLL_MS);
    };
    timer = setTimeout(() => void poll(), POLL_MS);
    try {
      // "Make it firmer" must work on the draft with the blanks the lawyer has typed in
      const typed = filledDraft.current;
      if (typed && draft?.run_id && draft.approval_status === "pending") {
        await api.saveDraft(draft.run_id, {
          document_english: typed.en ?? undefined, document_hindi: typed.hi ?? undefined,
        }).then(() => { filledDraft.current = null; }).catch(() => undefined);   // e.g. reviewed meanwhile
      }
      const res = await api.query({
        query: q, jurisdiction, run_id: runId,
        case_id: caseId || undefined, session_id: sessionRef.current,
      });
      sessionRef.current = res.session_id;  // follow-up questions keep the conversation
      setResult(res);
      if (res.has_document) {
        filledDraft.current = null;
        setDraft(res);
      }
      setAsked(q);
      setQuery("");
      setFacts(toFacts(res.case_facts));
      setFactsChanges(res.facts_changes ?? []);
      setFactsStatus(res.facts_status ?? "");
      files.clearDone();                    // they stay on the case; the box is ready for the next question
    } catch (err) {
      if (err instanceof NetworkError) {
        setError(err.timedOut ? t.queryTimedOut : t.queryNetworkError);
        setRetryQ(q);
      } else {
        setError(err instanceof ApiError ? err.message : (err as Error).message);
      }
    } finally {
      polling = false;
      clearTimeout(timer);
      setStage(null);
      setStartedAt(undefined);
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void ask();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key !== "Enter" || e.shiftKey || e.altKey) return;
    if (e.nativeEvent.isComposing) return;   // Enter that picks a word in a Hindi input method
    if (touchKeyboard() && !e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    void ask();
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    void files.add(Array.from(e.dataTransfer.files));
  };

  const onPaste = (e: ClipboardEvent) => {
    const pasted = Array.from(e.clipboardData.files);
    if (!pasted.length) return;              // plain text: the browser pastes it
    e.preventDefault();
    void files.add(pasted);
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
          {(inConversation || !!caseId || facts.items.length > 0) && (
            <button type="button" className="btn-secondary" title={t.newMatterHint} disabled={busy}
              onClick={() => void newMatter()}>{t.newMatter}</button>
          )}
        </div>
      </header>

      <div className="workspace">
        <section className="col-main" aria-label={t.research}>
          <form className={`composer${dragging ? " composer-drop" : ""}`} onSubmit={submit}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
            onDrop={onDrop}>
            <label htmlFor="q" className="sr-only">{inConversation ? t.followUpLabel : t.askLabel}</label>
            <textarea id="q" ref={inputRef} rows={inConversation ? 2 : 4} value={query} maxLength={4000}
              placeholder={draft ? t.draftPlaceholder : inConversation ? t.followUpPlaceholder : t.askPlaceholder}
              onChange={(e) => setQuery(e.target.value)} onKeyDown={onKeyDown} onPaste={onPaste} />
            {dragging && <p className="composer-drop-hint">{t.dropHere}</p>}
            <AttachmentList items={files.items} caseId={caseId} onRemove={(a) => void files.remove(a)} />
            <div className="composer-bar">
              <input ref={fileRef} type="file" accept={FILE_ACCEPT} multiple hidden data-testid="attach-input"
                onChange={(e) => { void files.add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
              <button type="button" className="btn-secondary btn-compact btn-attach" title={t.attachHint}
                disabled={busy} onClick={() => fileRef.current?.click()}><ClipIcon />{t.attach}</button>
              <VoiceInput onText={setQuery} disabled={busy} maxLength={4000} />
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
                    autoFocus readOnly={savingCase} onChange={(e) => setCaseTitle(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void saveCase(); } }} />
                  <button type="button" className="btn-secondary btn-compact" disabled={savingCase}
                    onClick={() => void saveCase()}>{savingCase ? t.savingCase : t.save}</button>
                  <button type="button" className="btn-link" disabled={savingCase} onClick={() => setCreating(false)}>{t.cancel}</button>
                </span>
              ) : (
                <span className="inline">
                  <label className="pill-select">
                    <span>{t.case}</span>
                    <select id="case" value={caseId} onChange={(e) => pickCase(e.target.value)} disabled={busy || files.busy}>
                      <option value="">{t.noCase}</option>
                      {cases.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
                    </select>
                  </label>
                  <button type="button" className="btn-link small-link" onClick={() => setCreating(true)}>+ {t.newCase}</button>
                </span>
              )}
              <span className="composer-submit">
                <span className="muted small kbd-hint">{t.askShortcut}</span>
                <button type="submit" className="btn-primary btn-ask" disabled={busy || files.busy || !query.trim()}>
                  {busy ? t.asking : files.busy ? t.readingFiles : (inConversation ? t.followUpLabel : t.ask)}
                  {!busy && <ArrowIcon />}
                </button>
              </span>
            </div>
          </form>

          {busy && (
            <section className="card working" aria-live="polite">
              <p className="label-strong">{t.workingTitle}</p>
              <Progress stage={stage} startedAt={startedAt} />
            </section>
          )}
          {error && (retryQ ? (
            <div className="alert alert-danger alert-retry" role="alert">
              <p>{error}</p>
              <button type="button" className="btn-secondary btn-compact" disabled={busy}
                onClick={() => void ask(retryQ)}>{t.retry}</button>
            </div>
          ) : <p className="alert alert-danger" role="alert">{error}</p>)}

          {result ? (
            <AnswerView result={result} question={asked} />
          ) : !busy && (
            <StartPanel cases={cases} active={activeCase} onExample={pickExample} onAsk={(q) => void ask(q)}
              onContinue={(id) => { pickCase(id); inputRef.current?.focus(); }} />
          )}
        </section>

        {showSide && (
          <aside className="col-side" aria-label={t.sources}>
            <FactsPanel facts={facts} changes={factsChanges} status={factsStatus}
              onSave={caseId || inConversation ? saveFacts : undefined} />
            {result && (result.sources.length > 0 || !!result.case_law?.length) && <SourcesPanel result={result} />}
            {draft && (
              <DraftPanel
                key={draft.run_id ?? ""}
                english={draft.document_english}
                hindi={draft.document_hindi}
                onChange={(en, hi) => {
                  filledDraft.current = en !== draft.document_english || hi !== draft.document_hindi ? { en, hi } : null;
                }}
                onSave={draft.approval_status === "pending" && draft.run_id ? async (en, hi) => {
                  await api.saveDraft(draft.run_id as string, {
                    document_english: en ?? undefined, document_hindi: hi ?? undefined,
                  });
                  filledDraft.current = null;
                } : undefined}
                footer={draft.approval_status !== "not_required" && (
                  <p className={`status status-${draft.approval_status}`}>{t.approval[draft.approval_status]}</p>
                )}
              />
            )}
          </aside>
        )}
      </div>
    </div>
  );
}

function StartPanel({ cases: list, active, onExample, onAsk, onContinue }: {
  cases: CaseRow[]; active?: CaseRow; onExample: (q: string) => void; onAsk: (q: string) => void;
  onContinue: (id: string) => void;
}) {
  const { t, lang } = useI18n();
  const recent = list.filter((c) => c.status === "active").slice(0, 3);
  if (active) {
    return (
      <section className="start" aria-labelledby="start-h">
        <h2 id="start-h" className="h-serif start-title">{t.caseStartTitle(active.title)}</h2>
        <div className="examples">
          {t.casePrompts.map((p) => (
            <button key={p} type="button" className="example" onClick={() => onAsk(p)}><span>{p}</span><ArrowIcon /></button>
          ))}
        </div>
      </section>
    );
  }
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

function ClipIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9" />
    </svg>
  );
}

function ArrowIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
  );
}
