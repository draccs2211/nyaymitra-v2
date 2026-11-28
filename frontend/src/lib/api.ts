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

/** One fact of the matter. source "lawyer" = typed or edited by the lawyer in the facts panel. */
export interface FactItem {
  category: FactCategory;
  text: string;
  source: "user" | "lawyer";
}

/** Running facts sheet of a matter (backend CaseFacts). */
export interface CaseFacts {
  summary: string;
  items: FactItem[];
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
  next_steps: string[];
  has_document: boolean;
  document_hindi: string | null;
  document_english: string | null;
  is_emergency: boolean;
  urgency_level: string;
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
  response_time_ms: number;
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
  facts: CaseFacts;
  documents: CaseDocument[];
  reviews: { run_id: string; status: ApprovalStatus; document_type: string | null;
    created_at: string | null; decided_at: string | null }[];
  /** `query` is null unless the server stores question text (STORE_QUERY_TEXT). */
  questions: { created_at: string | null; language: string; legal_domain: string;
    is_emergency: boolean; query: string | null }[];
  query_text_stored: boolean;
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

// The token lives in sessionStorage: it ends with the tab, which suits shared office machines.
const TOKEN_KEY = "nyaymitra.token";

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
    else sessionStorage.removeItem(TOKEN_KEY);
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
  const cd = res.headers.get("Content-Disposition") ?? "";
  const filename = /filename="([^"]+)"/.exec(cd)?.[1] ?? fallbackName;
  return { blob: await res.blob(), filename };
}

const post = <T>(path: string, data?: unknown) =>
  request<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) });
const put = <T>(path: string, data: unknown) => request<T>(path, { method: "PUT", body: JSON.stringify(data) });
const patch = <T>(path: string, data: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(data) });
const seg = encodeURIComponent;

export const api = {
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
  query: (data: QueryRequest) => post<QueryResponse>("/api/query", data),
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
};
