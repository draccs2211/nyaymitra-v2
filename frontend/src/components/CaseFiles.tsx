import { useCallback, useEffect, useRef, useState } from "react";
import { AiTextWarning } from "./AiTextWarning";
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
      <AiTextWarning warnings={data.warnings} message={t.aiTextRemovedSections} />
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
  // actions in flight ("delete:f1", "save-proposal"): their buttons are disabled and a second click does nothing
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set());
  const pendingRef = useRef(new Set<string>());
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

  /** `run` once per key: ignored while the same action is still running. */
  const once = async (key: string, fn: () => Promise<unknown>) => {
    if (pendingRef.current.has(key)) return;
    pendingRef.current.add(key);
    setPending(new Set(pendingRef.current));
    try {
      await run(fn);
    } finally {
      pendingRef.current.delete(key);
      setPending(new Set(pendingRef.current));
    }
  };
  const isPending = (key: string) => pending.has(key);

  const remove = (f: CaseFile) => once(`delete:${f.id}`, async () => {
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

  const saveProposal = () => once("save-proposal", async () => {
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
          <AiTextWarning warnings={proposal.data.warnings} message={t.aiTextRemoved} />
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
            {added.length > 0 && (
              <button type="button" className="btn-primary" disabled={isPending("save-proposal")}
                onClick={() => void saveProposal()}>{t.saveToFacts}</button>
            )}
            <button type="button" className="btn-link" disabled={isPending("save-proposal")}
              onClick={() => setProposal(null)}>{t.discard}</button>
          </div>
        </div>
      )}

      {files === null ? <p className="muted" style={{ minHeight: "4.5rem" }} aria-busy="true">{t.loading}</p>
        : files.length === 0 ? (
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
                  <button type="button" className="btn-link" disabled={isPending(`retry:${f.id}`)}
                    onClick={() => void once(`retry:${f.id}`, async () => { await api.retryCaseFile(caseId, f.id); await load(); })}>
                    {t.retry}
                  </button>
                )}
                <button type="button" className="btn-link" disabled={isPending(`download:${f.id}`)}
                  onClick={() => void once(`download:${f.id}`, async () => {
                    const { blob, filename } = await api.downloadCaseFile(caseId, f.id);
                    saveBlob(blob, filename);
                  })}>
                  {t.download}
                </button>
                <button type="button" className="btn-link btn-link-danger" disabled={isPending(`delete:${f.id}`)}
                  onClick={() => void remove(f)}>{t.deleteFile}</button>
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

/** One file's pages: the page picture next to its text, which the lawyer can correct.
 *  Pictures are kept as object URLs per page while the file is open (flipping back does not fetch again),
 *  the next page's picture is fetched ahead, and all of them are revoked when the viewer closes. */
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
  const urls = useRef(new Map<number, string>());
  const inflight = useRef(new Map<number, Promise<string | null>>());
  const generation = useRef(0);   // bumped on close: a picture arriving after that is dropped, not cached

  useEffect(() => {
    let live = true;
    api.caseFile(caseId, fileId).then((d) => {
      if (!live) return;
      setDetail(d);
      setIndex(0);
    }).catch((e) => live && setError((e as Error).message));
    return () => { live = false; };
  }, [caseId, fileId]);

  useEffect(() => {
    const cache = urls.current;
    const loading = inflight.current;
    return () => {
      generation.current += 1;
      cache.forEach((url) => URL.revokeObjectURL(url));
      cache.clear();
      loading.clear();
    };
  }, [caseId, fileId]);

  /** The page's picture URL (cached, or fetched once even when asked twice); null when unavailable. */
  const picture = useCallback((no: number): Promise<string | null> => {
    const have = urls.current.get(no);
    if (have) return Promise.resolve(have);
    const running = inflight.current.get(no);
    if (running) return running;
    const gen = generation.current;
    const p = api.caseFilePageImage(caseId, fileId, no).then(({ blob }) => {
      if (gen !== generation.current) return null;
      const url = URL.createObjectURL(blob);
      urls.current.set(no, url);
      return url;
    }).catch(() => null).finally(() => {
      if (gen === generation.current) inflight.current.delete(no);   // a failed page is tried again next time
    });
    inflight.current.set(no, p);
    return p;
  }, [caseId, fileId]);

  const pageNo = detail?.pages[index]?.page_no;
  const nextNo = detail?.pages[index + 1]?.page_no;

  useEffect(() => {
    if (pageNo === undefined) return;
    let live = true;
    const cached = urls.current.get(pageNo);
    setImage(cached ?? null);
    setImageFailed(false);
    void picture(pageNo).then((url) => {
      if (!live) return;
      if (url) setImage(url); else setImageFailed(true);
      if (nextNo !== undefined) void picture(nextNo);   // ahead of the next flip, after this page's own picture
    });
    return () => { live = false; };
  }, [pageNo, nextNo, picture]);

  if (error) return <p className="alert alert-danger" role="alert">{error}</p>;
  const page = detail?.pages[index];
  if (!detail || !page) return <p className="muted" style={{ minHeight: "20rem" }} aria-busy="true">{t.loading}</p>;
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
              // an A4 page's space is kept while its picture loads, so the box does not collapse and jump
              : <p className="muted small" aria-busy="true"
                style={{ aspectRatio: "210 / 297", maxHeight: "calc(70vh - 16px)", margin: 0 }}>{t.loading}</p>}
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
