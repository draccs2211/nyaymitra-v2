import { useCallback, useEffect, useRef, useState } from "react";
import { AnswerView, CaseLawList } from "../components/AnswerView";
import { DraftPanel } from "../components/DraftPanel";
import { FactsPanel, toFacts } from "../components/FactsPanel";
import { api, ApiError, type ApprovalRow, type ApprovalStatus, type QueryResponse } from "../lib/api";
import { canDecide, useAuth } from "../lib/auth";
import { humanize } from "../lib/draft";
import { useI18n } from "../lib/i18n";

const FILTERS: Array<ApprovalStatus | "all"> = ["pending", "approved", "rejected", "expired"];

export function Review() {
  const { t, lang } = useI18n();
  const { user } = useAuth();
  const [filter, setFilter] = useState<ApprovalStatus | "all">("pending");
  const [rows, setRows] = useState<ApprovalRow[] | null>(null);
  const [selected, setSelected] = useState<ApprovalRow | null>(null);
  // the detail on screen, with the run it belongs to: approve/reject post this run_id, never another row's
  const [shown, setShown] = useState<{ runId: string; data: QueryResponse } | null>(null);
  const [text, setText] = useState("");
  const [editing, setEditing] = useState(false);      // formatted answer by default; raw text only to edit
  const [docs, setDocs] = useState<{ en: string | null; hi: string | null }>({ en: null, hi: null });
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef(0);   // only the reply to the latest click is applied
  const detail = shown && selected && shown.runId === selected.run_id ? shown.data : null;

  const load = useCallback(() => {
    setRows(null);
    api.approvals(filter).then(setRows).catch((e) => { setRows([]); setError((e as Error).message); });
  }, [filter]);

  useEffect(load, [load]);

  const clearSelection = () => {
    request.current += 1;
    setSelected(null);
    setShown(null);
  };

  const open = async (row: ApprovalRow) => {
    const req = ++request.current;
    setSelected(row);
    setShown(null);
    setError("");
    setInfo("");
    setNotes("");
    setEditing(false);
    setDocs({ en: null, hi: null });   // the last row's draft edits must not go out with this one
    try {
      const d = await api.approval(row.run_id);
      if (req !== request.current) return;   // another row was clicked meanwhile
      setText(d.response);
      setShown({ runId: row.run_id, data: d });
    } catch (e) {
      if (req !== request.current) return;
      setError((e as Error).message);
      if (e instanceof ApiError && e.status === 410) load();   // expired: list status changed
    }
  };

  const decide = async (decision: "approved" | "rejected") => {
    if (!shown || !detail || busy) return;
    const runId = shown.runId;
    const req = request.current;
    setBusy(true);
    setError("");
    try {
      await api.decide(runId, {
        decision,
        notes: notes.trim(),
        edited_response: decision === "approved" && text !== detail.response ? text : undefined,
        // blanks the reviewer filled in the draft (only when approving, only if changed)
        edited_document_english: decision === "approved" && docs.en !== null && docs.en !== detail.document_english
          ? docs.en : undefined,
        edited_document_hindi: decision === "approved" && docs.hi !== null && docs.hi !== detail.document_hindi
          ? docs.hi : undefined,
      });
      setInfo(t.decided);
      if (req === request.current) clearSelection();   // the reviewer may have opened another row meanwhile
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const fmt = (iso: string | null) =>
    iso ? new Date(iso + (iso.endsWith("Z") ? "" : "Z")).toLocaleString(lang === "hi" ? "hi-IN" : "en-IN",
      { dateStyle: "medium", timeStyle: "short" }) : "";
  const mayDecide = !!(user && selected && selected.status === "pending" && canDecide(user, selected.requester_id));

  return (
    <div className="stack">
      <div className="row-between wrap">
        <div>
          <h1 className="h-serif h-page">{t.reviewTitle}</h1>
          <p className="muted">{t.reviewHint}</p>
        </div>
        <div className="pills" role="group" aria-label={t.filter}>
          {FILTERS.map((f) => (
            <button key={f} type="button" aria-pressed={filter === f} onClick={() => { setFilter(f); clearSelection(); }}>
              {t.statuses[f]}
            </button>
          ))}
        </div>
      </div>

      {info && <p className="alert alert-ok" role="status">{info}</p>}

      <div className="review">
        <section className="card list-card" aria-label={t.statuses[filter]}>
          {rows === null ? <p className="muted pad">{t.loading}</p>
            : rows.length === 0 ? <p className="muted pad">{t.nothingHere}</p>
              : (
                <ul className="queue">
                  {rows.map((r) => (
                    <li key={r.run_id}>
                      <button type="button" disabled={busy} aria-current={selected?.run_id === r.run_id ? "true" : undefined}
                        onClick={() => void open(r)}>
                        <span className="queue-title">{r.document_type ? humanize(r.document_type) : t.answerDoc}</span>
                        <span className="muted small">
                          {r.requester_id === user?.id ? t.you : t.colleague} · {fmt(r.created_at)}
                        </span>
                        {filter !== "pending" && <span className="small">{t.statuses[r.status]}</span>}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
        </section>

        <section className="card stack detail" aria-label={t.review}>
          {error && <p className="alert alert-danger" role="alert">{error}</p>}
          {!selected && !error && <p className="muted">{t.select}</p>}
          {selected && !detail && !error && <p className="muted">{t.loading}</p>}
          {selected && detail && (
            <>
              <h2 className="h-serif">
                {selected.document_type ? humanize(selected.document_type) : t.answerDoc}
              </h2>
              {(detail.case_facts?.items?.length ?? 0) > 0 && <FactsPanel facts={toFacts(detail.case_facts)} />}
              <div className="row-between">
                <span className="label-strong">{t.answerDoc}</span>
                {mayDecide && (
                  <button type="button" className="btn-link" aria-pressed={editing} onClick={() => setEditing((v) => !v)}>
                    {editing ? t.doneEditing : t.editAnswer}
                  </button>
                )}
              </div>
              {editing ? (
                <>
                  <label htmlFor="resp" className="sr-only">{t.responseLabel}</label>
                  <textarea id="resp" rows={16} value={text} onChange={(e) => setText(e.target.value)} />
                </>
              ) : (
                <AnswerView result={{ ...detail, response: text }} />
              )}
              <CaseLawList cases={detail.case_law ?? []} />
              {detail.has_document && (
                <DraftPanel key={selected.run_id} english={detail.document_english}
                  hindi={detail.document_hindi} editable={mayDecide}
                  onChange={(en, hi) => setDocs({ en, hi })} />
              )}
              {mayDecide ? (
                <>
                  <div className="field">
                    <label htmlFor="notes">{t.notes}</label>
                    <input id="notes" value={notes} placeholder={t.notesHint} onChange={(e) => setNotes(e.target.value)} />
                  </div>
                  <div className="actions">
                    <button type="button" className="btn-danger" disabled={busy || !notes.trim()}
                      onClick={() => void decide("rejected")}>{t.reject}</button>
                    <button type="button" className="btn-primary" disabled={busy}
                      onClick={() => void decide("approved")}>{t.approve}</button>
                  </div>
                </>
              ) : selected.status === "pending" && <p className="muted">{t.waitingSenior}</p>}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
