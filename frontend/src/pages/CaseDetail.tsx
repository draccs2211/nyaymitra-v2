import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { CaseFiles } from "../components/CaseFiles";
import { CaseContradictions } from "../components/CaseContradictions";
import { CaseTimeline } from "../components/CaseTimeline";
import { LimitationCard } from "../components/LimitationCard";
import { DraftPanel } from "../components/DraftPanel";
import { FactsPanel, toFacts } from "../components/FactsPanel";
import { api, ApiError, type CaseDetail as Detail, type CaseFacts, type CaseStatus } from "../lib/api";
import { humanize } from "../lib/draft";
import { printDocument } from "../lib/print";
import { fmtDate } from "../lib/format";
import { useI18n } from "../lib/i18n";

const STATUSES: CaseStatus[] = ["active", "closed", "archived"];

export type HistoryItem =
  | { kind: "question"; at: string | null; text: string | null; domain: string; language: string; emergency: boolean }
  | { kind: "review"; at: string | null; status: string; documentType: string | null };

/** Questions and reviews as one timeline, newest first. */
export function caseHistory(d: Pick<Detail, "questions" | "reviews">): HistoryItem[] {
  const items: HistoryItem[] = [
    ...d.questions.map((q) => ({ kind: "question" as const, at: q.created_at, text: q.query,
      domain: q.legal_domain, language: q.language, emergency: q.is_emergency })),
    ...d.reviews.map((r) => ({ kind: "review" as const, at: r.decided_at ?? r.created_at, status: r.status,
      documentType: r.document_type })),
  ];
  return items.sort((a, b) => (b.at ?? "").localeCompare(a.at ?? ""));
}

export function CaseDetail() {
  const { t, lang } = useI18n();
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [status, setStatus] = useState<CaseStatus>("active");
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState("");
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [docError, setDocError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const downloadingRef = useRef(false);   // one Word download at a time

  useEffect(() => {
    let live = true;
    setDetail(null);
    setError("");
    api.caseDetail(id).then((d) => {
      if (!live) return;
      setDetail(d);
      setTitle(d.title);
      setNotes(d.notes ?? "");
      setStatus(d.status);
      setOpenDoc(d.documents[0]?.id ?? null);
    }).catch((e) => live && setError(e instanceof ApiError && e.status === 404 ? t.nothingHere : (e as Error).message));
    return () => { live = false; };
  }, [id, t.nothingHere]);

  if (error) return <div className="stack"><Link to="/cases">← {t.backToCases}</Link><p className="alert alert-danger" role="alert">{error}</p></div>;
  if (!detail) return <p className="muted pad">{t.loading}</p>;

  const dirty = title.trim() !== detail.title || notes !== (detail.notes ?? "") || status !== detail.status;

  const saveDetails = async (e: FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    setBusy(true);
    setInfo("");
    try {
      const r = await api.updateCase(id, { title: title.trim(), notes, status });
      setDetail({ ...detail, title: r.title, notes: r.notes, status: r.status });
      setTitle(r.title);
      setInfo(t.caseSaved);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const saveFacts = async (f: CaseFacts) => {
    const saved = await api.saveCaseFacts(id, f);
    setDetail({ ...detail, facts: toFacts(saved) });
  };

  const history = caseHistory(detail);

  const downloadWord = async (docId: string, lang: "en" | "hi") => {
    if (downloadingRef.current) return;
    downloadingRef.current = true;
    setDownloading(true);
    setDocError("");
    try {
      const { blob, filename } = await api.downloadDocx(docId, lang);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setDocError((err as Error).message);
    } finally {
      downloadingRef.current = false;
      setDownloading(false);
    }
  };

  const savePdf = (title: string, status: string, lang: "en" | "hi", text: string) => {
    setDocError("");
    const banner = status === "final" ? undefined : t.draftBanner[lang];
    if (!printDocument({ text, title, lang, banner })) setDocError(t.popupBlocked);
  };

  return (
    <div className="stack">
      <Link to="/cases" className="small">← {t.backToCases}</Link>

      <form className="card stack" onSubmit={saveDetails} aria-label={t.case}>
        <div className="row-between wrap">
          <label htmlFor="case-title" className="sr-only">{t.caseTitle}</label>
          <input id="case-title" className="title-input h-serif" value={title} maxLength={300} required
            onChange={(e) => setTitle(e.target.value)} />
          <button type="button" className="btn-primary" onClick={() => navigate(`/?case=${encodeURIComponent(id)}`)}>
            {t.continueResearch}
          </button>
        </div>
        <p className="muted small">
          {t.created}: {fmtDate(detail.created_at, lang, false)}
          {detail.legal_domain && detail.legal_domain !== "general" ? ` · ${t.domains[detail.legal_domain] ?? humanize(detail.legal_domain)}` : ""}
        </p>
        <div className="form-row">
          <div className="field">
            <label htmlFor="case-status">{t.caseStatus}</label>
            <select id="case-status" value={status} onChange={(e) => setStatus(e.target.value as CaseStatus)}>
              {STATUSES.map((s) => <option key={s} value={s}>{t.caseStatuses[s]}</option>)}
            </select>
          </div>
        </div>
        <div className="field">
          <label htmlFor="case-notes">{t.caseNotes}</label>
          <textarea id="case-notes" rows={3} maxLength={10000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        <div className="inline">
          <button type="submit" className="btn-secondary" disabled={busy || !dirty || !title.trim()}>{t.save}</button>
          {info && !dirty && <span className="muted small" role="status">{info}</span>}
        </div>
      </form>

      <div className="workspace">
        <section className="col-main" aria-label={t.documents}>
          <FactsPanel facts={toFacts(detail.facts)} onSave={saveFacts} />

          <CaseFiles caseId={id} active={detail.status === "active"} facts={toFacts(detail.facts)}
            onSaveFacts={saveFacts} />

          <CaseTimeline caseId={id} />

          <CaseContradictions caseId={id} />

          <LimitationCard caseId={id} />

          <section className="card stack" aria-labelledby="docs-h">
            <h2 id="docs-h" className="h-serif h-card">{t.documents}</h2>
            {detail.documents.length === 0 ? <p className="muted">{t.noDocuments}</p> : (
              <ul className="doc-list">
                {detail.documents.map((d) => (
                  <li key={d.id}>
                    <div className="row-between wrap">
                      <span>
                        <span className="queue-title">{d.doc_type ? humanize(d.doc_type) : t.draft}</span>{" "}
                        <span className={`status status-doc-${d.status}`}>{t.docStatuses[d.status] ?? d.status}</span>
                      </span>
                      <span className="inline">
                        <span className="muted small">{fmtDate(d.created_at, lang)}</span>
                        <button type="button" className="btn-link" aria-expanded={openDoc === d.id}
                          onClick={() => setOpenDoc(openDoc === d.id ? null : d.id)}>
                          {openDoc === d.id ? t.hide : t.view}
                        </button>
                      </span>
                    </div>
                    {openDoc === d.id && (
                      <DraftPanel key={d.id} english={d.content_english} hindi={d.content_hindi}
                        editable={false} copyable title={d.doc_type ? humanize(d.doc_type) : t.draft}
                        actions={(lang, text) => (
                          <>
                            <button type="button" className="btn-secondary" disabled={downloading}
                              onClick={() => void downloadWord(d.id, lang)}>{t.downloadWord}</button>
                            <button type="button" className="btn-secondary" title={t.pdfHint}
                              onClick={() => savePdf(d.doc_type ? humanize(d.doc_type) : t.draft, d.status, lang, text)}>
                              {t.savePdf}
                            </button>
                          </>
                        )}
                        footer={docError ? <p className="alert alert-danger" role="alert">{docError}</p>
                          : d.status !== "final" ? <p className="muted small">{t.draftExportNote}</p> : null} />
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </section>

        <aside className="col-side" aria-labelledby="hist-h">
          <section className="card stack">
            <h2 id="hist-h" className="h-serif h-card">{t.history}</h2>
            {!detail.query_text_stored && detail.questions.length > 0 && (
              <p className="muted small">{t.textNotStored}</p>
            )}
            {history.length === 0 ? <p className="muted">{t.noHistory}</p> : (
              <ol className="timeline">
                {history.map((h, i) => (
                  <li key={i}>
                    <span className="muted small">{fmtDate(h.at, lang)}</span>
                    {h.kind === "question" ? (
                      <span>
                        <strong>{t.questionAsked}</strong>
                        {h.emergency && <span className="chip chip-danger">{t.emergency}</span>}
                        {h.text ? `: ${h.text}` : ` · ${t.domains[h.domain || "general"] ?? humanize(h.domain)} · ${t.languages[h.language] ?? h.language}`}
                      </span>
                    ) : (
                      <span>
                        <strong>{t.reviewEvent}</strong>
                        {h.documentType ? ` · ${humanize(h.documentType)}` : ""}{" "}
                        <span className={`status status-${h.status}`}>{t.statuses[h.status] ?? h.status}</span>
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
