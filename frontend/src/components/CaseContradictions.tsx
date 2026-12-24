import { useCallback, useEffect, useRef, useState } from "react";
import { api, type CaseContradictions as Saved, type Contradiction, type ContradictionCheck,
  type ContradictionSide } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { AiTextWarning } from "./AiTextWarning";

function Side({ side }: { side: ContradictionSide }) {
  const { t } = useI18n();
  return (
    <blockquote className="quote small">
      “{side.quote}” <span className="tag">{side.ref || t.factsSheet}</span>
    </blockquote>
  );
}

function Point({ c }: { c: Contradiction }) {
  const { t } = useI18n();
  return (
    <span className="stack-tight">
      <span>
        <span className="tag">{t.topicLabels[c.topic] ?? c.topic}</span>{" "}
        {c.text}
        {c.status === "resolved" && <> <span className="chip chip-muted">{t.resolved}</span></>}
      </span>
      <Side side={c.a} />
      <Side side={c.b} />
    </span>
  );
}

export function CaseContradictions({ caseId }: { caseId: string }) {
  const { t } = useI18n();
  const [saved, setSaved] = useState<Saved | null>(null);
  const [check, setCheck] = useState<ContradictionCheck | null>(null);
  const [keep, setKeep] = useState<Set<string>>(new Set());
  const [checking, setChecking] = useState(false);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);   // one save at a time, even before the disabled buttons re-render
  const [error, setError] = useState("");
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    try {
      setSaved(await api.contradictions(caseId));
    } catch (e) {
      setError((e as Error).message);
      setSaved((s) => s ?? { items: [] });
    }
  }, [caseId]);

  useEffect(() => { void load(); }, [load]);

  const save = async (items: Contradiction[]) => {
    if (busyRef.current) return false;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      setSaved(await api.saveContradictions(caseId, { items }));
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const runCheck = async () => {
    setChecking(true);
    setError("");
    try {
      const r = await api.checkContradictions(caseId);
      setCheck(r);
      setKeep(new Set(r.proposals.map((p) => p.id)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setChecking(false);
    }
  };

  const toggle = (id: string) => setKeep((k) => {
    const next = new Set(k);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  const saveChecked = async () => {
    if (!check || !saved) return;
    if (await save([...saved.items, ...check.proposals.filter((p) => keep.has(p.id))])) setCheck(null);
  };

  const update = (id: string, change: Partial<Contradiction>) =>
    saved ? save(saved.items.map((c) => (c.id === id ? { ...c, ...change } : c))) : Promise.resolve(false);

  const remove = async (id: string) => {
    if (!saved || !window.confirm(t.confirmDeleteContradiction)) return;
    await save(saved.items.filter((c) => c.id !== id));
  };

  const saveNote = async (id: string) => {
    if (await update(id, { note: note.trim() })) setNoteFor(null);
  };

  return (
    <section className="card stack" aria-labelledby="contradictions-h">
      <div className="row-between wrap">
        <h2 id="contradictions-h" className="h-serif h-card">{t.contradictions}</h2>
        <button type="button" className="btn-secondary" disabled={checking || busy} onClick={() => void runCheck()}>
          {checking ? t.checkingContradictions : t.checkContradictions}
        </button>
      </div>
      <p className="muted small">{t.contradictionsHint}</p>
      {error && <p className="alert alert-danger" role="alert">{error}</p>}

      {check && (
        <div className="facts-proposal stack" role="region" aria-label={t.proposedContradictions}>
          <strong>{t.proposedContradictions}</strong>
          {check.proposals.length === 0 ? <p className="muted">{t.noNewContradictions}</p> : (
            <ul className="doc-list">
              {check.proposals.map((p) => (
                <li key={p.id}>
                  <label className="suggestion">
                    <input type="checkbox" checked={keep.has(p.id)} onChange={() => toggle(p.id)} />
                    <Point c={p} />
                  </label>
                </li>
              ))}
            </ul>
          )}
          {check.dropped > 0 && <p className="muted small">{t.contradictionsDropped(check.dropped)}</p>}
          {check.files_skipped.length > 0 && (
            <p className="alert alert-warn small">{t.contradictionFilesSkipped(check.files_skipped.length)}</p>
          )}
          <AiTextWarning warnings={check.warnings} message={t.aiTextRemovedCheck} />
          {check.proposals.length > 0 && <p className="muted small">{t.contradictionsProposalHint}</p>}
          <div className="inline">
            {check.proposals.length > 0 && (
              <button type="button" className="btn-primary" disabled={busy || keep.size === 0}
                onClick={() => void saveChecked()}>
                {t.saveSelected}
              </button>
            )}
            <button type="button" className="btn-link" onClick={() => setCheck(null)}>{t.discard}</button>
          </div>
        </div>
      )}

      {saved === null ? <p className="muted" style={{ minHeight: "4.5rem" }} aria-busy="true">{t.loading}</p> : saved.items.length === 0 ? (
        <p className="muted">{t.noContradictions}</p>
      ) : (
        <ul className="doc-list">
          {saved.items.map((c) => (
            <li key={c.id} className="stack-tight">
              <Point c={c} />
              {c.note && noteFor !== c.id && <p className="small"><em>{t.addNote}:</em> {c.note}</p>}
              {noteFor === c.id && (
                <form className="stack-tight" onSubmit={(e) => { e.preventDefault(); void saveNote(c.id); }}>
                  <label className="stack-tight small">
                    {t.noteLabel}
                    <textarea rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
                  </label>
                  <div className="inline">
                    <button type="submit" className="btn-secondary" disabled={busy}>{t.save}</button>
                    <button type="button" className="btn-link" onClick={() => setNoteFor(null)}>{t.cancel}</button>
                  </div>
                </form>
              )}
              <div className="inline wrap">
                <button type="button" className="btn-link small" disabled={busy}
                  onClick={() => void update(c.id, { status: c.status === "open" ? "resolved" : "open" })}>
                  {c.status === "open" ? t.markResolved : t.reopen}
                </button>
                <button type="button" className="btn-link small"
                  onClick={() => { setNoteFor(c.id); setNote(c.note); }}>
                  {t.addNote}
                </button>
                <button type="button" className="btn-link btn-link-danger small" disabled={busy}
                  onClick={() => void remove(c.id)}>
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
