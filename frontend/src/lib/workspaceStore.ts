import type { CaseFacts, QueryResponse } from "./api";
import { WORKSPACE_KEY } from "./api";

/** The research screen's current matter, so a page refresh or a visit to another page does not lose it. */
export interface SavedWorkspace {
  sessionId?: string;
  caseId: string;
  jurisdiction: string;
  query: string;
  asked: string;
  result: QueryResponse | null;
  /** The answer that brought the latest draft (it stays on screen while other questions are asked). */
  draft?: QueryResponse | null;
  facts: CaseFacts;
}

// Same as the server's working session (SESSION_TTL_SECONDS in backend/main.py): an older
// conversation is gone there too, so only the selected case is restored.
export const KEEP_MS = 60 * 60 * 1000;

/** Kept in sessionStorage like the sign-in token: it ends with the tab, and signing out removes it (setToken). */
export function saveWorkspace(w: SavedWorkspace, now = Date.now()): void {
  try {
    sessionStorage.setItem(WORKSPACE_KEY, JSON.stringify({ ...w, savedAt: now }));
  } catch {
    /* storage blocked or full: the matter just won't survive a reload */
  }
}

/** `caseParam`: the case asked for in the address (?case=); a saved matter of another case is not restored. */
export function loadWorkspace(caseParam: string | null, now = Date.now()): Partial<SavedWorkspace> {
  try {
    const raw = sessionStorage.getItem(WORKSPACE_KEY);
    const saved = raw ? (JSON.parse(raw) as SavedWorkspace & { savedAt: number }) : null;
    if (!saved || (caseParam && saved.caseId !== caseParam)) return { caseId: caseParam ?? "" };
    if (now - saved.savedAt > KEEP_MS) return { caseId: saved.caseId, jurisdiction: saved.jurisdiction };
    return saved;
  } catch {
    return { caseId: caseParam ?? "" };
  }
}
