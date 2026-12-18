import { useCallback, useEffect, useRef, useState } from "react";
import {
  api, type CaseFacts, type CaseFile, type CaseFileDetail, type CaseFilePage, type FactItem, type FactsProposal,
  type FileProvisions,
} from "../lib/api";
import { fmtDate } from "../lib/format";
import { AgreementReviewPanel } from "./AgreementReview";
import { useI18n } from "../lib/i18n";

const POLL_MS = 3000;
const ACCEPT = ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png";

/** "245 KB", "3.4 MB" */
export function fmtSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Items of the proposed sheet that the current sheet does not have (what the file adds). */
export function addedFacts(current: CaseFacts, proposed: CaseFacts): FactItem[] {
  const have = new Set(current.items.map((i) => i.text.trim().toLowerCase()));
  return proposed.items.filter((i) => !have.has(i.text.trim().toLowerCase()));
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The sections a file lists, with BNS counterparts of IPC sections. Nothing is saved. */
export function SectionsPanel({ name, data, onClose }: { name: string; data: FileProvisions; onClose: () => void }) {
  const { t } = useI18n();
  return (
    <div className="facts-proposal stack" role="region" aria-label={t.sectionsTitle}>
      <strong>{t.sectionsTitle}: {name}</strong>
      {data.provisions.length === 0 ? <p className="muted">{t.noSections}</p> : (
        <ul className="sections-list">
          {data.provisions.map((p, n) => (
            <li key={n}>
              <span className="label-strong">{p.act_as_written || p.act} {p.section}</span>
              <span className="tag">{p.ref}</span>{" "}
              {p.ipc ? (
                p.ipc.carried_into_bns
                  ? <span>→ {p.ipc.bns.map((b) => `BNS ${b.section}${b.title ? ` — ${b.title}` : ""}`).join("; ")}</span>
                  : <span className="muted">{t.notCarried}</span>
              ) : p.act.endsWith("Penal Code, 1860") ? <span className="muted">{t.notInIpcTable}</span>
                : p.in_corpus ? <span>— {p.title}</span> : <span className="muted">{t.notInCorpus}</span>}
            </li>
          ))}
        </ul>
      )}
      {data.dropped > 0 && <p className="muted small">{t.sectionsDropped(data.dropped)}</p>}
      {data.savings && <p className="alert alert-warn small">{t.ipcNote(data.savings.title)}</p>}
      <p className="muted small">{t.sectionsHint}</p>
      <div><button type="button" className="btn-link" onClick={onClose}>{t.hide}</button></div>
    </div>
  );
}

interface Props {
  caseId: string;
  /** Uploads only to active cases (closed cases' files are deleted after the retention period). */
  active: boolean;
  facts: CaseFacts;
  onSaveFacts: (f: CaseFacts) => Promise<void>;
}

export function CaseFiles({ caseId, active, facts, onSaveFacts }: Props) {
  const { t, lang } = useI18n();
  const [files, setFiles] = useState<CaseFile[] | null>(null);
  const [error, setError] = useState("");
  const [uploading, setUploading] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const [proposal, setProposal] = useState<{ fileId: string; data: FactsProposal } | null>(null);
  const [factsBusy, setFactsBusy] = useState<string | null>(null);
  const [sections, setSections] = useState<{ fileId: string; data: FileProvisions } | null>(null);
  const [sectionsBusy, setSectionsBusy] = useState<string | null>(null);
  const [reviewId, setReviewId] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      setFiles(await api.caseFiles(caseId));
    } catch (e) {
      setError((e as Error).message);
      setFiles((f) => f ?? []);
    }
  }, [caseId]);

  useEffect(() => { void load(); }, [load]);

  // poll while text is being read
  const processing = (files ?? []).some((f) => f.status === "processing");
  useEffect(() => {
    if (!processing) return;
    const timer = setTimeout(() => void load(), POLL_MS);
    return () => clearTimeout(timer);
  }, [processing, files, load]);

  const upload = async (list: FileList | null) => {
    if (!list?.length) return;
    setUploading(true);
    setError("");
    const failed: string[] = [];
    for (const file of Array.from(list)) {
      try {
        await api.uploadCaseFile(caseId, file);
      } catch (e) {
        failed.push(`${file.name}: ${(e as Error).message}`);
      }
    }
    if (inputRef.current) inputRef.current.value = "";
    setUploading(false);
    if (failed.length) setError(failed.join("\n"));
    await load();
  };

  const run = async (fn: () => Promise<unknown>) => {
    setError("");
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const remove = (f: CaseFile) => run(async () => {
    if (!window.confirm(t.confirmDeleteFile(f.name))) return;
    await api.deleteCaseFile(caseId, f.id);
    if (openId === f.id) setOpenId(null);
    if (proposal?.fileId === f.id) setProposal(null);
    if (sections?.fileId === f.id) setSections(null);
    if (reviewId === f.id) setReviewId(null);
    await load();
  });

  const askFacts = (fileId: string, pages?: number[]) => run(async () => {
    setFactsBusy(fileId);
    try {
      setProposal({ fileId, data: await api.factsFromFile(caseId, fileId, pages) });
    } finally {
      setFactsBusy(null);
    }
  });

  const askSections = (fileId: string) => run(async () => {
    setSectionsBusy(fileId);
    try {
      setSections({ fileId, data: await api.provisionsInFile(caseId, fileId) });
    } finally {
      setSectionsBusy(null);
    }
  });

  const saveProposal = () => run(async () => {
    if (!proposal) return;
    await onSaveFacts(proposal.data.facts);
    setProposal(null);
  });

  const added = proposal ? addedFacts(facts, proposal.data.facts) : [];

  return (
    <section className="card stack" aria-labelledby="files-h">
      <div className="row-between wrap">
        <h2 id="files-h" className="h-serif h-card">{t.caseFiles}</h2>
        {active && (
          <>
            <input ref={inputRef} id="case-file-input" type="file" accept={ACCEPT} multiple className="sr-only"
              onChange={(e) => void upload(e.target.files)} disabled={uploading} />
            <label htmlFor="case-file-input" className={`btn-secondary${uploading ? " disabled" : ""}`} role="button">
              {uploading ? t.uploading : t.uploadFiles}
            </label>
          </>
        )}
      </div>
      <p className="muted small">{active ? t.caseFilesHint : t.caseClosedNoUpload}</p>
      {error && <p className="alert alert-danger pre-line" role="alert">{error}</p>}

      {proposal && (
        <div className="facts-proposal stack" role="region" aria-label={t.proposedFacts}>
          <strong>{t.proposedFacts}</strong>
          {(proposal.data.warnings ?? []).length > 0 && (
            <div className="alert alert-danger" role="alert">
              <p>{t.aiTextRemoved}</p>
              <ul>{(proposal.data.warnings ?? []).map((w, n) => <li key={n}><span className="tag">{w.ref}</span> “{w.quote}”</li>)}</ul>
            </div>
          )}
          {added.length === 0 ? <p className="muted">{t.noNewFacts}</p> : (
            <ul>
              {added.map((i, n) => (
                <li key={n}>
                  <span className="muted small">{t.factCategories[i.category]}:</span> {i.text}
                  {i.ref && <span className="tag">{i.ref}</span>}
                </li>
              ))}
            </ul>
          )}
          {proposal.data.changes.length > 0 && (
            <div className="facts-changes"><ul>{proposal.data.changes.map((c, n) => <li key={n}>{c}</li>)}</ul></div>
          )}
          <p className="muted small">{t.proposalHint}</p>
          <div className="inline">
            {added.length > 0 && <button type="button" className="btn-primary" onClick={() => void saveProposal()}>{t.saveToFacts}</button>}
            <button type="button" className="btn-link" onClick={() => setProposal(null)}>{t.discard}</button>
          </div>
        </div>
      )}

      {files === null ? <p className="muted">{t.loading}</p> : files.length === 0 ? (
        <p className="muted">{t.noCaseFiles}</p>
      ) : (
        <ul className="doc-list">
          {files.map((f) => (
            <li key={f.id}>
              <div className="row-between wrap">
                <span>
                  <span className="queue-title">{f.name}</span>{" "}
                  <span className={`status status-file-${f.status}`}>{t.fileStatuses[f.status] ?? f.status}</span>
                </span>
                <span className="muted small">{fmtSize(f.size_bytes)} · {fmtDate(f.created_at, lang)}</span>
              </div>
              {f.status === "ready" && (
                <p className="muted small">
                  {t.pageCount(f.page_count ?? 0)}{f.ocr_pages ? ` · ${t.ocrCount(f.ocr_pages)}` : ""}
                </p>
              )}
              {f.status === "ready" && f.low_confidence_pages.length > 0 && (
                <p className="alert alert-warn small">{t.checkPages(f.low_confidence_pages)}</p>
              )}
              {f.status === "failed" && (
                <p className="alert alert-danger small">{t.fileErrors[f.error ?? "internal"] ?? t.fileErrors.internal}</p>
              )}
              <div className="inline wrap">
                {f.status === "ready" && (
                  <>
                    <button type="button" className="btn-link" aria-expanded={openId === f.id}
                      onClick={() => setOpenId(openId === f.id ? null : f.id)}>
                      {openId === f.id ? t.hide : t.viewText}
                    </button>
                    <button type="button" className="btn-link" disabled={factsBusy !== null}
                      onClick={() => void askFacts(f.id)}>
                      {factsBusy === f.id ? t.readingFacts : t.addToFacts}
                    </button>
                    <button type="button" className="btn-link" disabled={sectionsBusy !== null}
                      onClick={() => void askSections(f.id)}>
                      {sectionsBusy === f.id ? t.readingSections : t.findSections}
                    </button>
                    <button type="button" className="btn-link" aria-expanded={reviewId === f.id}
                      onClick={() => setReviewId(reviewId === f.id ? null : f.id)}>
                      {t.agreementReview}
                    </button>
                    {f.has_review && <span className="tag">{t.reviewSavedTag}</span>}
                  </>
                )}
                {f.status === "failed" && (
                  <button type="button" className="btn-link"
                    onClick={() => void run(async () => { await api.retryCaseFile(caseId, f.id); await load(); })}>
                    {t.retry}
                  </button>
                )}
                <button type="button" className="btn-link"
                  onClick={() => void run(async () => {
                    const { blob, filename } = await api.downloadCaseFile(caseId, f.id);
                    saveBlob(blob, filename);
                  })}>
                  {t.download}
                </button>
                <button type="button" className="btn-link btn-link-danger" onClick={() => void remove(f)}>{t.deleteFile}</button>
              </div>
              {sections?.fileId === f.id && (
                <SectionsPanel name={f.name} data={sections.data} onClose={() => setSections(null)} />
              )}
              {reviewId === f.id && (
                <AgreementReviewPanel caseId={caseId} fileId={f.id} name={f.name}
                  onClose={() => setReviewId(null)} onChanged={() => void load()} />
              )}
              {openId === f.id && (
                <FileViewer caseId={caseId} fileId={f.id} factsBusy={factsBusy !== null}
                  onFacts={(pages) => void askFacts(f.id, pages)} onChanged={() => void load()} />
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** One file's pages: the page picture next to its text, which the lawyer can correct. */
function FileViewer({ caseId, fileId, factsBusy, onFacts, onChanged }: {
  caseId: string; fileId: string; factsBusy: boolean;
  onFacts: (pages: number[]) => void; onChanged: () => void;
}) {
  const { t } = useI18n();
  const [detail, setDetail] = useState<CaseFileDetail | null>(null);
  const [index, setIndex] = useState(0);
  const [image, setImage] = useState<string | null>(null);
  const [imageFailed, setImageFailed] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    api.caseFile(caseId, fileId).then((d) => {
      if (!live) return;
      setDetail(d);
      setIndex(0);
    }).catch((e) => live && setError((e as Error).message));
    return () => { live = false; };
  }, [caseId, fileId]);

  const pageNo = detail?.pages[index]?.page_no;

  useEffect(() => {
    if (pageNo === undefined) return;
    let live = true;
    let url: string | null = null;
    setImage(null);
    setImageFailed(false);
    api.caseFilePageImage(caseId, fileId, pageNo).then(({ blob }) => {
      if (!live) return;
      url = URL.createObjectURL(blob);
      setImage(url);
    }).catch(() => live && setImageFailed(true));
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [caseId, fileId, pageNo]);

  if (error) return <p className="alert alert-danger" role="alert">{error}</p>;
  const page = detail?.pages[index];
  if (!detail || !page) return <p className="muted">{t.loading}</p>;
  const total = detail.pages.length;

  return (
    <div className="file-viewer stack">
      {total > 1 && (
        <div className="inline">
          <button type="button" className="btn-link" disabled={index === 0} onClick={() => setIndex(index - 1)}>
            ← {t.prevPage}
          </button>
          <span className="small" aria-live="polite">{t.pageOf(index + 1, total)}</span>
          <button type="button" className="btn-link" disabled={index >= total - 1} onClick={() => setIndex(index + 1)}>
            {t.nextPage} →
          </button>
        </div>
      )}
      <div className="file-viewer-grid">
        <div className="page-image">
          {image ? <img src={image} alt={t.pageImageAlt(page.page_no)} />
            : imageFailed ? <p className="muted small">{t.pageImageUnavailable}</p>
              : <p className="muted small">{t.loading}</p>}
        </div>
        <PageEditor key={page.page_no} caseId={caseId} fileId={fileId} page={page} factsBusy={factsBusy}
          onFacts={onFacts}
          onSaved={(saved) => {
            setDetail({ ...detail, pages: detail.pages.map((p, i) => (i === index ? saved : p)) });
            onChanged();
          }} />
      </div>
    </div>
  );
}

/** The text of one page (state starts from that page's text: keyed by page number). */
function PageEditor({ caseId, fileId, page, factsBusy, onFacts, onSaved }: {
  caseId: string; fileId: string; page: CaseFilePage; factsBusy: boolean;
  onFacts: (pages: number[]) => void; onSaved: (p: CaseFilePage) => void;
}) {
  const { t } = useI18n();
  const [text, setText] = useState(page.text);
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState("");
  const [error, setError] = useState("");

  const save = async () => {
    setBusy(true);
    setError("");
    try {
      onSaved(await api.editCaseFilePage(caseId, fileId, page.page_no, text));
      setInfo(t.textSaved);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      <label htmlFor={`page-text-${fileId}`} className="label-strong small">
        {t.pageText}
        {page.method === "ocr" && <span className="tag">{t.ocrTag}</span>}
        {page.edited && <span className="tag">{t.correctedTag}</span>}
      </label>
      {page.low_confidence && <p className="alert alert-warn small">{t.lowConfidence}</p>}
      <textarea id={`page-text-${fileId}`} rows={14} value={text} maxLength={100000}
        onChange={(e) => { setText(e.target.value); setInfo(""); }} />
      <p className="muted small">{t.pageTextHint}</p>
      {error && <p className="alert alert-danger" role="alert">{error}</p>}
      <div className="inline wrap">
        <button type="button" className="btn-secondary" disabled={busy || text === page.text}
          onClick={() => void save()}>{t.saveText}</button>
        <button type="button" className="btn-link" disabled={factsBusy || text !== page.text || !page.text.trim()}
          onClick={() => onFacts([page.page_no])}>{t.addPageToFacts}</button>
        {info && <span className="muted small" role="status">{info}</span>}
      </div>
    </div>
  );
}
