import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type CaseFileStatus } from "../lib/api";
import { useI18n } from "../lib/i18n";

const POLL_MS = 2500;
export const FILE_ACCEPT = ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png";

export interface Attachment {
  key: string;
  name: string;
  status: "uploading" | CaseFileStatus;
  fileId?: string;
  /** server message (upload refused) or the file's error code (reading failed) */
  error?: string;
}

/** Files attached from the question box. They are stored on the case, so one is created when none is selected. */
export function useAttachments(caseId: string, ensureCase: () => Promise<string>) {
  const [items, setItems] = useState<Attachment[]>([]);
  const patch = (key: string, p: Partial<Attachment>) =>
    setItems((list) => list.map((a) => (a.key === key ? { ...a, ...p } : a)));

  const processing = items.some((a) => a.status === "processing");
  useEffect(() => {
    if (!processing || !caseId) return;
    const timer = setInterval(() => {
      api.caseFiles(caseId).then((files) => setItems((list) => list.map((a) => {
        const f = files.find((x) => x.id === a.fileId);
        return f ? { ...a, status: f.status, error: f.error ?? undefined } : a;
      }))).catch(() => { /* next tick tries again */ });
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [processing, caseId]);

  const add = async (files: File[]) => {
    if (!files.length) return;
    const batch = files.map((file) => ({ file, key: crypto.randomUUID() }));
    setItems((list) => [...list, ...batch.map(({ file, key }) => ({ key, name: file.name, status: "uploading" as const }))]);
    let target: string;
    try {
      target = await ensureCase();
    } catch (e) {
      batch.forEach(({ key }) => patch(key, { status: "failed", error: (e as Error).message }));
      return;
    }
    for (const { file, key } of batch) {
      try {
        const f = await api.uploadCaseFile(target, file);
        patch(key, { status: f.status, fileId: f.id, error: f.error ?? undefined });
      } catch (e) {
        patch(key, { status: "failed", error: (e as Error).message });
      }
    }
  };

  const remove = async (a: Attachment) => {
    if (a.fileId) {
      try {
        await api.deleteCaseFile(caseId, a.fileId);
      } catch (e) {
        patch(a.key, { error: (e as Error).message });
        return;
      }
    }
    setItems((list) => list.filter((x) => x.key !== a.key));
  };

  return {
    items, add, remove,
    clear: () => setItems([]),
    /** after an answer: files still being uploaded or read stay in the list */
    clearDone: () => setItems((list) => list.filter((a) => a.status === "uploading" || a.status === "processing")),
    busy: items.some((a) => a.status === "uploading" || a.status === "processing"),
  };
}

export function AttachmentList({ items, caseId, onRemove }: {
  items: Attachment[]; caseId: string; onRemove: (a: Attachment) => void;
}) {
  const { t } = useI18n();
  if (!items.length) return null;
  return (
    <ul className="attachments" aria-label={t.attachedFiles}>
      {items.map((a) => (
        <li key={a.key} className={`attachment attachment-${a.status}`}>
          <span className="attachment-name" title={a.name}>{a.name}</span>
          <span className="small" role="status">
            {a.status === "uploading" ? t.uploading : t.fileStatuses[a.status]}
            {a.error && `: ${t.fileErrors[a.error] ?? a.error}`}
          </span>
          {a.status === "ready" && caseId && <Link className="small" to={`/cases/${caseId}`}>{t.openFile}</Link>}
          {a.status !== "uploading" && (
            <button type="button" className="attachment-x" aria-label={t.removeFile(a.name)} title={t.removeFile(a.name)}
              onClick={() => { if (!a.fileId || window.confirm(t.confirmDeleteFile(a.name))) onRemove(a); }}>×</button>
          )}
        </li>
      ))}
    </ul>
  );
}
