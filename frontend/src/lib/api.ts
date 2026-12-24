// Typed client for the FastAPI backend (backend/main.py). Shapes mirror its response models.

export type Role = "admin" | "senior" | "associate";

export interface Me {
  id: string;
  name: string;
  email: string;
  role: Role;
  firm_id: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user_name: string;
  user_role: Role;
}

export type ApprovalStatus = "not_required" | "pending" | "approved" | "rejected" | "expired";

export const FACT_CATEGORIES = [
  "parties", "dates", "amounts", "place", "events", "documents", "client_goal", "other",
] as const;
export type FactCategory = (typeof FACT_CATEGORIES)[number];

/**
 * One fact of the matter. source "lawyer" = typed or edited by the lawyer in the facts panel;
 * "document" = read from an uploaded case file, `ref` says where ("FIR.pdf, p.2").
 */
export interface FactItem {
  category: FactCategory;
  text: string;
  source: "user" | "lawyer" | "document";
  ref?: string;
}

/** Running facts sheet of a matter (backend CaseFacts). */
export interface CaseFacts {
  summary: string;
  items: FactItem[];
}

/** Citation card of one corpus source, built from the corpus document only (backend utils/sources.source_detail). */
export interface SourceDetail {
  label: string;                       // the entry of `sources` it belongs to
  kind: "provision" | "old_ipc" | "summary";
  act: string;
  section: string;
  title: string;
  jurisdiction: string;                // "IN" or e.g. "IN-UP"
  repealed_by: string;
  repealed_from: string;
  notes: string[];                     // a court's ruling, an India Code footnote, an amendment NyayMitra applied
  excerpt: string;                     // the opening words of the text
  version: string;                     // where NyayMitra's copy of the text comes from
}

export interface QueryResponse {
  session_id: string;
  response: string;
  confidence_score: number;
  legal_domain: string;
  missing_facts: string[];
  uncertainties: string[];
  questions_for_lawyer: string[];
  sources: string[];
  /** One card per entry of `sources` that is a corpus document (none for "no provision found"). */
  source_details?: SourceDetail[];
  next_steps: string[];
  has_document: boolean;
  document_hindi: string | null;
  document_english: string | null;
  is_emergency: boolean;
  urgency_level: string;
  /** the writer may harm themselves: the reply is the support text with the helpline, shown without the urgent banner */
  support_reply?: boolean;
  human_approval_needed: boolean;
  source_status: Record<string, string>;
  missing_fields: string[];
  unverified_citations: string[];
  tokens_used: number;
  run_id: string | null;
  approval_status: ApprovalStatus;
  case_facts: Partial<CaseFacts>;
  facts_changes: string[];
  facts_status: "" | "updated" | "unchanged" | "unavailable";
  /** Passages of the case's uploaded files the answer was given ("FIR.pdf, p.2"). */
  case_documents?: string[];
  /** Indian Kanoon judgments (discovery only), shown under the "powered by IKanoon" logo. */
  case_law?: CaseLaw[];
  response_time_ms: number;
}

export interface CaseLaw {
  title: string;
  court: string;
  date: string;
  url: string;
  /** Indian Kanoon's search headline: the words that matched, not what the court held */
  snippet?: string;
}

export interface QueryRequest {
  query: string;
  jurisdiction: string;
  run_id?: string;
  session_id?: string;
  case_id?: string;
}

export interface RunProgress {
  run_id: string;
  status: "running" | "awaiting_approval" | "completed";
  stage: string;
  next: string[];
}

export interface ApprovalRow {
  run_id: string;
  status: ApprovalStatus;
  requester_id: string;
  case_id: string | null;
  document_type: string | null;
  created_at: string | null;
  decided_at: string | null;
  reviewer_id: string | null;
}

export type CaseStatus = "active" | "closed" | "archived";

export interface CaseRow {
  id: string;
  title: string;
  legal_domain: string;
  status: CaseStatus;
  created_at: string;
  last_activity: string | null;
  query_count: number;
  document_count: number;
  fact_count: number;
  /** earliest limitation last date from today on */
  next_deadline?: { last_date: string; article: string } | null;
}

export interface CaseDocument {
  id: string;
  run_id: string | null;
  doc_type: string | null;
  status: "draft" | "final" | "rejected" | "sent";
  content_english: string | null;
  content_hindi: string | null;
  created_at: string | null;
}

export interface CaseDetail {
  id: string;
  title: string;
  legal_domain: string;
  status: CaseStatus;
  notes: string | null;
  created_at: string | null;
  updated_at: string | null;
  closed_at?: string | null;
  facts: CaseFacts;
  documents: CaseDocument[];
  reviews: { run_id: string; status: ApprovalStatus; document_type: string | null;
    created_at: string | null; decided_at: string | null }[];
  /** `query` is null unless the server stores question text (STORE_QUERY_TEXT). */
  questions: { created_at: string | null; language: string; legal_domain: string;
    is_emergency: boolean; query: string | null }[];
  query_text_stored: boolean;
}

export type CaseFileStatus = "processing" | "ready" | "failed";

/** A document or photo uploaded to a case (no page text). */
export interface CaseFile {
  id: string;
  case_id: string;
  name: string;
  media_type: "application/pdf" | "image/jpeg" | "image/png";
  size_bytes: number;
  status: CaseFileStatus;
  /** Short code when failed: unreadable, too_many_pages, ocr_unavailable, interrupted, ... */
  error: string | null;
  page_count: number | null;
  ocr_pages: number | null;
  /** OCR pages to check against the picture (low confidence or nothing read). */
  low_confidence_pages: number[];
  /** the lawyer saved an agreement review for this file */
  has_review?: boolean;
  created_at: string | null;
  processed_at: string | null;
}

export interface CaseFilePage {
  page_no: number;
  text: string;
  method: "text" | "ocr";
  confidence: number | null;
  low_confidence: boolean;
  edited: boolean;
}

export interface CaseFileDetail extends CaseFile {
  pages: CaseFilePage[];
}

/** Facts sheet with what a file adds; not saved until the lawyer saves it. */
export interface FactsProposal {
  facts: CaseFacts;
  changes: string[];
  tokens_used: number;
  /** Sentences addressed to an AI that were taken out of the file's text before the facts were read. */
  warnings?: { ref: string; quote: string }[];
}

/** A provision a case file itself lists (e.g. an FIR's sections), checked to be on its page. */
export interface FileProvision {
  act: string;
  act_as_written: string;
  section: string;
  ref: string;
  in_corpus: boolean;
  title: string;
  /** IPC sections: BNS counterparts from the mapping table; null = not in the table */
  ipc: { carried_into_bns: boolean; bns: { section: string; title: string }[] } | null;
}

/** One term of an agreement: neutral summary + the exact words (checked on the page). */
export interface ReviewClause {
  heading: string;
  summary: string;
  quote: string;
  ref: string;
}

/** A term such agreements usually state that this one does not: a question for the lawyer. */
export interface ReviewGap {
  point: string;
  question: string;
}

/** A provision from NyayMitra's texts that may bear on the agreement (text from the corpus). */
export interface ReviewProvision {
  act: string;
  section: string;
  title: string;
  jurisdiction: string;
  repealed_by: string;
  excerpt: string;
  /** the AI's pointer: which term, what to check */
  why: string;
}

export interface AgreementReview {
  agreement_type: string;
  clauses: ReviewClause[];
  not_written: ReviewGap[];
  provisions: ReviewProvision[];
  /** laws named only: not in NyayMitra's texts, not checked */
  outside_corpus: string[];
  created_at: string;
}

export interface AgreementReviewProposal {
  review: AgreementReview;
  dropped: number;
  tokens_used: number;
  /** sentences addressed to an AI, taken out of the file before the model read it */
  warnings?: { ref: string; quote: string }[];
}

export interface FileProvisions {
  provisions: FileProvision[];
  dropped: number;
  /** BNS s.358 (Repeal and savings), when the file lists IPC sections */
  savings: { act: string; section: string; title: string } | null;
  tokens_used: number;
  /** sentences addressed to an AI, taken out of the file before the model read it */
  warnings?: { ref: string; quote: string }[];
}

export interface LimitationArticle {
  number: string;
  title: string;
  division: string;
  description: string;
  period_text: string;
  time_from: string;
  periods: { text: string; countable: boolean }[];
}

export interface LimitationInfo {
  articles: LimitationArticle[];
  check_sections: { section: string; title: string }[];
  s12_title: string;
  s29_title: string;
}

export interface LimitationDeadline {
  id: string;
  proceeding: string;
  article: string;
  article_title: string;
  period_index: number;
  period_text: string;
  start_date: string;
  start_note: string;
  /** start day excluded (s.12(1)) */
  last_date: string;
  created_at: string;
}

export interface LimitationSuggestion {
  article: LimitationArticle;
  why: string;
  start_event: TimelineEvent | null;
}

export interface TimelineEvent {
  /** ISO, possibly partial: "2026-03-05", "2026-03" or "2026" */
  date: string;
  text: string;
  date_text?: string;
  source?: "document" | "facts" | "lawyer";
  ref?: string;
  /** the full date is not written in the source: check it */
  uncertain?: boolean;
}

export interface CaseTimeline {
  events: TimelineEvent[];
}

/** Saved events + new ones from the facts and files; not saved until the lawyer saves it. */
export interface TimelineProposal {
  timeline: CaseTimeline;
  added: number;
  dropped: number;
  files_used: string[];
  files_skipped: string[];
  tokens_used: number;
  /** sentences addressed to an AI, taken out of the files before the model read them */
  warnings?: { ref: string; quote: string }[];
}

export type ContradictionTopic = "date" | "amount" | "name" | "place" | "sequence" | "other";

/** What one source says: an exact quote and where (page ref; empty ref = the facts sheet). */
export interface ContradictionSide {
  quote: string;
  /** the differing detail, as written inside the quote */
  value?: string;
  source: "document" | "facts";
  ref: string;
}

/** Two sources that say different things about the same point. No view on which is right. */
export interface Contradiction {
  id: string;
  topic: ContradictionTopic;
  text: string;
  a: ContradictionSide;
  b: ContradictionSide;
  status: "open" | "resolved";
  note: string;
}

export interface CaseContradictions {
  items: Contradiction[];
}

/** New points (both quotes found in their sources); nothing saved until the lawyer saves. */
export interface ContradictionCheck {
  proposals: Contradiction[];
  dropped: number;
  files_used: string[];
  files_skipped: string[];
  tokens_used: number;
  warnings?: { ref: string; quote: string }[];
}

export interface FirmSummary {
  id: string;
  name: string;
  plan: string;
  members: number;
  active_members: number;
  tokens_used_today: number;
  queries_today: number;
  /** 0 = no limit */
  daily_token_budget: number;
  /** search ranking: "paused" = answers use the basic order (e.g. 429: reranker key limit used up) */
  reranker?: {
    state: "ok" | "paused" | "off" | "unknown";
    paused_for_seconds?: number | null;
    last_error_status?: number | null;
    last_error_at?: string | null;
  };
  /** Indian Kanoon case-law search, from its last search: "refused" = HTTP 403 (token or prepaid balance) */
  case_law_search?: {
    state: "ok" | "refused" | "error" | "off" | "unknown";
    last_error_at?: string;
    last_ok_at?: string;
  };
}

export interface Member {
  id: string;
  name: string;
  email: string;
  role: Role;
  is_active: boolean;
  created_at: string | null;
  last_active: string | null;
  queries_30d: number;
}

export interface InviteRow {
  id: string;
  email: string;
  role: Role;
  status: "open" | "used" | "expired";
  expires_at: string;
}

export interface NewInvite {
  invite_token: string;
  email: string;
  role: Role;
  expires_at: string;
}

export interface Decision {
  decision: "approved" | "rejected";
  notes: string;
  edited_response?: string;
  /** Approve only: the draft with its blanks filled. */
  edited_document_english?: string;
  edited_document_hindi?: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

/** A question longer than this gets no answer on screen (the server's run is not cancelled). */
export const QUERY_TIMEOUT_MS = 180_000;

/** The request never got an HTTP reply: it timed out (`timedOut`) or the connection dropped. */
export class NetworkError extends Error {
  constructor(public timedOut: boolean, message: string) {
    super(message);
    this.name = "NetworkError";
  }
}

/** Like AbortSignal.timeout, but its timer can be cleared once the reply is in. */
function timeoutSignal(ms: number): { signal: AbortSignal; clear: () => void } {
  const c = new AbortController();
  const id = setTimeout(() => c.abort(new DOMException("The request timed out", "TimeoutError")), ms);
  return { signal: c.signal, clear: () => clearTimeout(id) };
}

// The token lives in sessionStorage: it ends with the tab, which suits shared office machines.
const TOKEN_KEY = "nyaymitra.token";
/** The research screen's current matter (lib/workspaceStore.ts); removed with the token. */
export const WORKSPACE_KEY = "nyaymitra.workspace";

export function getToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else {
      sessionStorage.removeItem(TOKEN_KEY);
      sessionStorage.removeItem(WORKSPACE_KEY);
    }
  } catch {
    /* storage blocked: the session just won't survive a reload */
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void): void {
  onUnauthorized = fn;
}

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

/** FastAPI errors: {"detail": "text"} or {"detail": [{"msg": ...}, ...]} for validation. */
export function errorMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => (d as { msg?: string })?.msg).filter(Boolean);
    if (msgs.length) return msgs.join("; ");
  }
  return fallback;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(BASE + path, { ...init, headers });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && token) onUnauthorized();
    throw new ApiError(res.status, errorMessage(body, `Request failed (${res.status})`));
  }
  return body as T;
}

/** The UTF-8 file name of Content-Disposition (filename*=UTF-8''...), else the ASCII one. */
export function dispositionName(cd: string, fallback: string): string {
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd)?.[1];
  if (star) {
    try {
      return decodeURIComponent(star);
    } catch {
      /* malformed: use the plain name */
    }
  }
  return /filename="([^"]+)"/.exec(cd)?.[1] ?? fallback;
}

/** Binary download (e.g. .docx). File name from Content-Disposition when readable. */
async function requestFile(path: string, fallbackName: string): Promise<{ blob: Blob; filename: string }> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(BASE + path, { headers });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    if (res.status === 401 && token) onUnauthorized();
    throw new ApiError(res.status, errorMessage(body, `Request failed (${res.status})`));
  }
  const filename = dispositionName(res.headers.get("Content-Disposition") ?? "", fallbackName);
  return { blob: await res.blob(), filename };
}

/**
 * Upload a file as the raw request body (the server reads it into memory and encrypts it;
 * multipart would be spooled to an unencrypted temporary file).
 */
function uploadFile<T>(path: string, file: File): Promise<T> {
  return request<T>(path, {
    method: "POST",
    body: file,
    headers: { "Content-Type": file.type || "application/octet-stream", "X-File-Name": encodeURIComponent(file.name) },
  });
}

const post = <T>(path: string, data?: unknown) =>
  request<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) });
const put = <T>(path: string, data: unknown) => request<T>(path, { method: "PUT", body: JSON.stringify(data) });
const patch = <T>(path: string, data: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(data) });
const seg = encodeURIComponent;

export const api = {
  /** Speech to text for the question box: the recording as the raw body; nothing is stored. */
  transcribe(audio: Blob, language: "" | "en" | "hi") {
    const q = language ? `?language=${language}` : "";
    return request<{ text: string }>(`/api/transcribe${q}`, {
      method: "POST",
      body: audio,
      headers: { "Content-Type": audio.type || "audio/webm" },
    });
  },
  login(email: string, password: string) {
    // OAuth2 password form (backend uses OAuth2PasswordRequestForm)
    const form = new URLSearchParams({ username: email, password });
    return request<TokenResponse>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
  },
  register(data: { name: string; email: string; password: string; invite_token: string }) {
    return post<TokenResponse>("/api/auth/register", data);
  },
  me: () => request<Me>("/api/auth/me"),
  logout: () => post<{ status: string }>("/api/auth/logout"),
  /** Only this call has a time limit: a run can take a minute, a stuck one should not spin forever. */
  async query(data: QueryRequest): Promise<QueryResponse> {
    const { signal, clear } = timeoutSignal(QUERY_TIMEOUT_MS);
    try {
      const res = await request<QueryResponse | null>("/api/query", {
        method: "POST", body: JSON.stringify(data), signal,
      });
      // the limit ran out while the body was being read (request() reads a failed body as null)
      if (res === null && signal.aborted) throw new NetworkError(true, "The request timed out");
      return res as QueryResponse;
    } catch (e) {
      if (e instanceof NetworkError) throw e;
      if (e instanceof ApiError) throw e;
      const name = (e as { name?: string } | null)?.name;
      throw new NetworkError(name === "TimeoutError" || name === "AbortError", (e as Error)?.message ?? String(e));
    } finally {
      clear();
    }
  },
  runProgress: (runId: string) => request<RunProgress>(`/api/runs/${encodeURIComponent(runId)}`),
  approvals: (status: ApprovalStatus | "all" = "pending") =>
    request<ApprovalRow[]>(`/api/approvals?status=${status}`),
  approval: (runId: string) => request<QueryResponse>(`/api/approvals/${encodeURIComponent(runId)}`),
  decide: (runId: string, d: Decision) => post<QueryResponse>(`/api/approvals/${encodeURIComponent(runId)}`, d),
  cases: (status: CaseStatus | "all" = "all") => request<CaseRow[]>(`/api/cases?status=${status}`),
  caseDetail: (caseId: string) => request<CaseDetail>(`/api/cases/${seg(caseId)}`),
  updateCase: (caseId: string, d: { title?: string; notes?: string; status?: CaseStatus }) =>
    patch<{ id: string; title: string; status: CaseStatus; notes: string | null }>(`/api/cases/${seg(caseId)}`, d),
  createCase: (title: string) => post<{ id: string; title: string }>("/api/cases", { title }),
  caseFacts: (caseId: string) => request<CaseFacts>(`/api/cases/${seg(caseId)}/facts`),
  saveCaseFacts: (caseId: string, f: CaseFacts) => put<CaseFacts>(`/api/cases/${seg(caseId)}/facts`, f),
  saveSessionFacts: (sessionId: string, f: CaseFacts) => put<CaseFacts>(`/api/sessions/${seg(sessionId)}/facts`, f),
  saveDraft: (runId: string, d: { document_english?: string; document_hindi?: string }) =>
    put<{ run_id: string; document_id: string; status: string }>(`/api/approvals/${seg(runId)}/draft`, d),
  downloadDocx: (docId: string, lang: "en" | "hi") =>
    requestFile(`/api/documents/${seg(docId)}/download?lang=${lang}`, `document_${lang}.docx`),
  firm: () => request<FirmSummary>("/api/firms/me"),
  members: () => request<Member[]>("/api/firms/users"),
  updateMember: (userId: string, d: { role?: Role; is_active?: boolean }) =>
    post<{ id: string; role: Role; is_active: boolean }>(`/api/firms/users/${seg(userId)}`, d),
  invites: () => request<InviteRow[]>("/api/firms/invites"),
  invite: (email: string, role: Role) => post<NewInvite>("/api/firms/invites", { email, role }),
  cancelInvite: (inviteId: string) => request<null>(`/api/firms/invites/${seg(inviteId)}`, { method: "DELETE" }),
  endSession: (sessionId: string) => request<null>(`/api/sessions/${seg(sessionId)}`, { method: "DELETE" }),
  // case files (documents/photos uploaded to a case)
  caseFiles: (caseId: string) => request<CaseFile[]>(`/api/cases/${seg(caseId)}/files`),
  caseFile: (caseId: string, fileId: string) =>
    request<CaseFileDetail>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}`),
  uploadCaseFile: (caseId: string, file: File) => uploadFile<CaseFile>(`/api/cases/${seg(caseId)}/files`, file),
  editCaseFilePage: (caseId: string, fileId: string, pageNo: number, text: string) =>
    put<CaseFilePage>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/pages/${pageNo}`, { text }),
  retryCaseFile: (caseId: string, fileId: string) =>
    post<CaseFile>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/retry`),
  deleteCaseFile: (caseId: string, fileId: string) =>
    request<null>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}`, { method: "DELETE" }),
  downloadCaseFile: (caseId: string, fileId: string) =>
    requestFile(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/download`, "document"),
  caseFilePageImage: (caseId: string, fileId: string, pageNo: number) =>
    requestFile(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/pages/${pageNo}/image`, "page.png"),
  factsFromFile: (caseId: string, fileId: string, pages?: number[]) =>
    post<FactsProposal>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/facts`, pages ? { pages } : {}),
  provisionsInFile: (caseId: string, fileId: string) =>
    post<FileProvisions>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/provisions`, {}),
  reviewFile: (caseId: string, fileId: string) =>
    post<AgreementReviewProposal>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/review`, {}),
  savedReview: (caseId: string, fileId: string) =>
    request<{ review: AgreementReview | null }>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/review`),
  saveReview: (caseId: string, fileId: string, review: AgreementReview) =>
    put<{ review: AgreementReview }>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/review`, { review }),
  deleteReview: (caseId: string, fileId: string) =>
    request<{ review: null }>(`/api/cases/${seg(caseId)}/files/${seg(fileId)}/review`, { method: "DELETE" }),
  // limitation
  limitationInfo: () => request<LimitationInfo>("/api/limitation/articles"),
  limitation: (caseId: string) => request<{ deadlines: LimitationDeadline[] }>(`/api/cases/${seg(caseId)}/limitation`),
  suggestArticles: (caseId: string, proceeding: string) =>
    post<{ suggestions: LimitationSuggestion[]; special_law: boolean; tokens_used: number }>(
      `/api/cases/${seg(caseId)}/limitation/suggest`, { proceeding }),
  addDeadline: (caseId: string, d: { proceeding: string; article: string; period_index: number;
    start_date: string; start_note: string }) =>
    post<{ deadlines: LimitationDeadline[] }>(`/api/cases/${seg(caseId)}/limitation/deadlines`, d),
  deleteDeadline: (caseId: string, id: string) =>
    request<{ deadlines: LimitationDeadline[] }>(`/api/cases/${seg(caseId)}/limitation/deadlines/${seg(id)}`,
      { method: "DELETE" }),
  // case timeline
  timeline: (caseId: string) => request<CaseTimeline>(`/api/cases/${seg(caseId)}/timeline`),
  saveTimeline: (caseId: string, t: CaseTimeline) => put<CaseTimeline>(`/api/cases/${seg(caseId)}/timeline`, t),
  buildTimeline: (caseId: string) => post<TimelineProposal>(`/api/cases/${seg(caseId)}/timeline/build`, {}),
  // contradictions between the case's sources
  contradictions: (caseId: string) => request<CaseContradictions>(`/api/cases/${seg(caseId)}/contradictions`),
  saveContradictions: (caseId: string, c: CaseContradictions) =>
    put<CaseContradictions>(`/api/cases/${seg(caseId)}/contradictions`, c),
  checkContradictions: (caseId: string) =>
    post<ContradictionCheck>(`/api/cases/${seg(caseId)}/contradictions/check`, {}),
};
