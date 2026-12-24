import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type AgreementReview as Review, type AgreementReviewProposal } from "../lib/api";
import { fmtDate } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { AiTextWarning } from "./AiTextWarning";

type Kept = { clauses: Set<number>; not_written: Set<number>; provisions: Set<number> };

const all = (r: Review): Kept => ({
  clauses: new Set(r.clauses.map((_, i) => i)),
  not_written: new Set(r.not_written.map((_, i) => i)),
  provisions: new Set(r.provisions.map((_, i) => i)),
});

/** The review with only the items the lawyer kept. */
export function keptReview(r: Review, kept: Kept): Review {
  return {
    ...r,
    clauses: r.clauses.filter((_, i) => kept.clauses.has(i)),
    not_written: r.not_written.filter((_, i) => kept.not_written.has(i)),
    provisions: r.provisions.filter((_, i) => kept.provisions.has(i)),
  };
}

/** Shows a review; with `kept`/`onToggle`, every item gets a keep checkbox (proposal). */
function ReviewView({ r, kept, onToggle }: {
  r: Review; kept?: Kept; onToggle?: (list: keyof Kept, i: number) => void;
}) {
  const { t } = useI18n();
  const item = (list: keyof Kept, i: number, body: ReactNode) => (
    <li key={i}>
      {kept && onToggle ? (
        <label className="suggestion">
          <input type="checkbox" checked={kept[list].has(i)} onChange={() => onToggle(list, i)} />
          <span className="stack-tight">{body}</span>
        </label>
      ) : <span className="stack-tight">{body}</span>}
    </li>
  );

  if (!r.agreement_type && r.clauses.length === 0) return <p className="muted">{t.notAnAgreement}</p>;
  return (
    <div className="stack">
      {r.agreement_type && <p><strong>{t.agreementType}:</strong> {r.agreement_type}</p>}
      {r.clauses.length > 0 && (
        <div className="stack-tight">
          <span className="label-strong">{t.reviewTerms}</span>
          <ul className="doc-list">
            {r.clauses.map((c, i) => item("clauses", i, <>
              <span><strong>{c.heading}:</strong> {c.summary}</span>
              <blockquote className="quote small">“{c.quote}” <span className="tag">{c.ref}</span></blockquote>
            </>))}
          </ul>
        </div>
      )}
      {r.not_written.length > 0 && (
        <div className="stack-tight">
          <span className="label-strong">{t.reviewNotWritten}</span>
          <ul className="doc-list">
            {r.not_written.map((g, i) => item("not_written", i, <span><strong>{g.point}:</strong> {g.question}</span>))}
          </ul>
        </div>
      )}
      {r.provisions.length > 0 && (
        <div className="stack-tight">
          <span className="label-strong">{t.reviewProvisions}</span>
          <ul className="doc-list">
            {r.provisions.map((p, i) => item("provisions", i, <>
              <span>
                <strong>{p.act}{p.section ? ` — ${/^[A-Za-z]/.test(p.section) ? p.section : `s.${p.section}`}` : ""}</strong>
                {p.title && <> · {p.title}</>}
                {p.jurisdiction !== "IN" && <> <span className="tag">{t.onlyIn(p.jurisdiction)}</span></>}
              </span>
              {p.why && <span className="small"><em>{t.aiReason}:</em> {p.why}</span>}
              {p.excerpt && (
                <details className="small"><summary>{t.provisionText}</summary><p className="pre-wrap">{p.excerpt}</p></details>
              )}
            </>))}
          </ul>
        </div>
      )}
      {r.outside_corpus.length > 0 && (
        <p className="alert alert-warn small">{t.outsideCorpus} {r.outside_corpus.join(", ")}</p>
      )}
    </div>
  );
}

export function AgreementReviewPanel({ caseId, fileId, name, onClose, onChanged }: {
  caseId: string; fileId: string; name: string; onClose: () => void; onChanged: () => void;
}) {
  const { t, lang } = useI18n();
  const [saved, setSaved] = useState<Review | null | undefined>(undefined);
  const [proposal, setProposal] = useState<AgreementReviewProposal | null>(null);
  const [kept, setKept] = useState<Kept | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);   // one action at a time, even before the disabled buttons re-render
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    api.savedReview(caseId, fileId)
      .then((r) => { if (live) setSaved(r.review); })
      .catch((e: Error) => { if (live) { setError(e.message); setSaved(null); } });
    return () => { live = false; };
  }, [caseId, fileId]);

  const act = async (fn: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const run = () => act(async () => {
    const p = await api.reviewFile(caseId, fileId);
    setProposal(p);
    setKept(all(p.review));
  });

  const save = () => act(async () => {
    if (!proposal || !kept) return;
    setSaved((await api.saveReview(caseId, fileId, keptReview(proposal.review, kept))).review);
    setProposal(null);
    onChanged();
  });

  const remove = () => act(async () => {
    if (!window.confirm(t.confirmDeleteReview)) return;
    await api.deleteReview(caseId, fileId);
    setSaved(null);
    onChanged();
  });

  const toggle = (list: keyof Kept, i: number) => setKept((k) => {
    if (!k) return k;
    const next = new Set(k[list]);
    if (next.has(i)) next.delete(i); else next.add(i);
    return { ...k, [list]: next };
  });

  const usable = proposal && (proposal.review.agreement_type || proposal.review.clauses.length > 0);
  return (
    <div className="facts-proposal stack" role="region" aria-label={t.agreementReview}>
      <strong>{t.agreementReview}: {name}</strong>
      <p className="muted small">{t.agreementReviewHint}</p>
      {error && <p className="alert alert-danger" role="alert">{error}</p>}
      {saved === undefined ? <p className="muted" style={{ minHeight: "4.5rem" }} aria-busy="true">{t.loading}</p> : proposal && kept ? (
        <>
          <AiTextWarning warnings={proposal.warnings} message={t.aiTextRemovedReview} />
          <ReviewView r={proposal.review} kept={kept} onToggle={toggle} />
          {proposal.dropped > 0 && <p className="muted small">{t.termsDropped(proposal.dropped)}</p>}
          {usable && <p className="muted small">{t.reviewProposalHint}</p>}
          <div className="inline">
            {usable && (
              <button type="button" className="btn-primary" disabled={busy} onClick={() => void save()}>
                {t.saveReview}
              </button>
            )}
            <button type="button" className="btn-link" disabled={busy} onClick={() => setProposal(null)}>{t.discard}</button>
          </div>
        </>
      ) : (
        <>
          {saved && (
            <>
              <p className="muted small">{t.reviewSavedOn(fmtDate(saved.created_at, lang, false))}</p>
              <ReviewView r={saved} />
            </>
          )}
          <div className="inline wrap">
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => void run()}>
              {busy ? t.reviewing : saved ? t.reviewAgain : t.reviewAgreement}
            </button>
            {saved && (
              <button type="button" className="btn-link btn-link-danger" disabled={busy} onClick={() => void remove()}>
                {t.deleteReview}
              </button>
            )}
            <button type="button" className="btn-link" onClick={onClose}>{t.hide}</button>
          </div>
        </>
      )}
    </div>
  );
}
