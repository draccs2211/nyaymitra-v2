import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { api, type FirmSummary, type InviteRow, type Member, type NewInvite, type Role } from "../lib/api";
import { useAuth } from "../lib/auth";
import { fmtDate } from "../lib/format";
import { useI18n } from "../lib/i18n";

const ROLES: Role[] = ["associate", "senior", "admin"];

/** Share link for an invite code (the Invite page reads ?token=). */
export function inviteLink(token: string, origin = window.location.origin): string {
  return `${origin}/invite?token=${encodeURIComponent(token)}`;
}

/** Percentage of the daily budget used, 0–100 (0 when there is no limit). */
export function usagePercent(used: number, budget: number): number {
  if (!budget || budget <= 0) return 0;
  return Math.min(100, Math.round((used / budget) * 100));
}

export function Firm() {
  const { t, lang } = useI18n();
  const { user } = useAuth();
  const [summary, setSummary] = useState<FirmSummary | null>(null);
  const [members, setMembers] = useState<Member[] | null>(null);
  const [invites, setInvites] = useState<InviteRow[] | null>(null);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("associate");
  const [created, setCreated] = useState<NewInvite | null>(null);
  const [copied, setCopied] = useState<"" | "code" | "link">("");
  const [confirming, setConfirming] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const isAdmin = !!user && user.role === "admin" && !!user.firm_id;
  const num = (n: number) => n.toLocaleString(lang === "hi" ? "hi-IN" : "en-IN");

  const load = useCallback(() => {
    const fail = (e: unknown) => setError((e as Error).message);
    api.firm().then(setSummary).catch(fail);
    api.members().then(setMembers).catch((e) => { setMembers([]); fail(e); });
    api.invites().then(setInvites).catch((e) => { setInvites([]); fail(e); });
  }, []);

  useEffect(() => { if (isAdmin) load(); }, [isAdmin, load]);

  if (!isAdmin) return <Navigate to="/" replace />;

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const sendInvite = (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim()) return;
    void run(async () => {
      const inv = await api.invite(email.trim(), role);
      setCreated(inv);
      setCopied("");
      setEmail("");
      setRole("associate");
    });
  };

  const copy = async (what: "code" | "link", text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
    } catch {
      /* clipboard blocked: the code is selectable */
    }
  };

  const pct = summary ? usagePercent(summary.tokens_used_today, summary.daily_token_budget) : 0;

  return (
    <div className="stack">
      <div>
        <h1 className="h-serif h-page">{summary?.name ?? t.firm}</h1>
        <p className="muted">
          {t.firmHint}
          {summary && ` · ${t.membersCount(summary.active_members)}`}
        </p>
      </div>

      {error && <p className="alert alert-danger" role="alert">{error}</p>}

      <div className="workspace">
        <section className="col-main">
          <form className="card stack" onSubmit={sendInvite} aria-labelledby="inv-h">
            <h2 id="inv-h" className="h-serif h-card">{t.inviteColleague}</h2>
            <div className="form-row">
              <div className="field grow">
                <label htmlFor="inv-email">{t.email}</label>
                <input id="inv-email" type="email" required maxLength={254} autoComplete="off" value={email}
                  onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="inv-role">{t.role}</label>
                <select id="inv-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
                  {ROLES.map((r) => <option key={r} value={r}>{t.roles[r]}</option>)}
                </select>
              </div>
              <button type="submit" className="btn-primary" disabled={busy || !email.trim()}>{t.sendInvite}</button>
            </div>
            <p className="muted small">{t.roleHelp}</p>

            {created && (
              <div className="invite-result" role="status">
                <p>{t.inviteCreated(created.email)}</p>
                <code className="mono invite-code">{created.invite_token}</code>
                <p className="muted small">
                  {t.roles[created.role]} · {t.inviteExpires}: {fmtDate(created.expires_at, lang, false)}
                </p>
                <div className="inline">
                  <button type="button" className="btn-secondary" onClick={() => void copy("code", created.invite_token)}>
                    {copied === "code" ? t.copied : t.copyCode}
                  </button>
                  <button type="button" className="btn-secondary"
                    onClick={() => void copy("link", inviteLink(created.invite_token))}>
                    {copied === "link" ? t.copied : t.copyLink}
                  </button>
                  <button type="button" className="btn-link" onClick={() => setCreated(null)}>{t.done}</button>
                </div>
              </div>
            )}
          </form>

          <section className="card stack" aria-labelledby="mem-h">
            <h2 id="mem-h" className="h-serif h-card">{t.membersTitle}</h2>
            <p className="muted small">{t.roleChangeNote}</p>
            {members === null ? <p className="muted">{t.loading}</p> : (
              <ul className="member-list">
                {members.map((m) => {
                  const self = m.id === user?.id;
                  return (
                    <li key={m.id} className={m.is_active ? "" : "member-inactive"}>
                      <div className="member-main">
                        <span className="queue-title">{m.name}{self && ` (${t.you})`}</span>
                        <span className="muted small">{m.email}</span>
                        <span className="muted small">
                          {t.lastActive}: {m.last_active ? fmtDate(m.last_active, lang) : t.never}
                          {" · "}{t.questions30d}: {num(m.queries_30d)}
                          {!m.is_active && <span className="chip chip-danger">{t.inactive}</span>}
                        </span>
                      </div>
                      <div className="inline">
                        <label className="sr-only" htmlFor={`role-${m.id}`}>{t.role}</label>
                        <select id={`role-${m.id}`} value={m.role} disabled={self || busy}
                          onChange={(e) => void run(() => api.updateMember(m.id, { role: e.target.value as Role }))}>
                          {ROLES.map((r) => <option key={r} value={r}>{t.roles[r]}</option>)}
                        </select>
                        {!self && (m.is_active ? (
                          confirming === m.id ? (
                            <span className="inline confirm">
                              <span className="small">{t.confirmDeactivate(m.name)}</span>
                              <button type="button" className="btn-danger" disabled={busy}
                                onClick={() => { setConfirming(null); void run(() => api.updateMember(m.id, { is_active: false })); }}>
                                {t.confirm}
                              </button>
                              <button type="button" className="btn-link" onClick={() => setConfirming(null)}>{t.cancel}</button>
                            </span>
                          ) : (
                            <button type="button" className="btn-link" onClick={() => setConfirming(m.id)}>{t.deactivate}</button>
                          )
                        ) : (
                          <button type="button" className="btn-link" disabled={busy}
                            onClick={() => void run(() => api.updateMember(m.id, { is_active: true }))}>
                            {t.reactivate}
                          </button>
                        ))}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </section>

        <aside className="col-side">
          <section className="card stack" aria-labelledby="use-h">
            <h2 id="use-h" className="h-serif h-card">{t.usageToday}</h2>
            {summary === null ? <p className="muted">{t.loading}</p> : (
              <>
                <p className="usage-figure">
                  {summary.daily_token_budget > 0
                    ? t.usageOf(num(summary.tokens_used_today), num(summary.daily_token_budget))
                    : t.usageNoLimit(num(summary.tokens_used_today))}
                </p>
                {summary.daily_token_budget > 0 && (
                  <div className="meter" role="meter" aria-label={t.usageToday} aria-valuemin={0}
                    aria-valuemax={100} aria-valuenow={pct}>
                    <span className={pct >= 90 ? "meter-fill meter-high" : "meter-fill"} style={{ width: `${pct}%` }} />
                  </div>
                )}
                <p className="muted small">{t.queriesToday(summary.queries_today)} · {t.usageReset}</p>
                {summary.reranker?.state === "paused" && (
                  <p className="alert alert-warn" role="status">
                    {t.rerankPaused(Math.max(1, Math.ceil((summary.reranker.paused_for_seconds ?? 0) / 60)),
                      summary.reranker.last_error_status === 429)}
                  </p>
                )}
                {summary.reranker?.state === "off" && <p className="muted small">{t.rerankOff}</p>}
                {summary.case_law_search?.state === "refused" && (
                  <p className="alert alert-warn" role="status">{t.caseLawRefused}</p>
                )}
                {summary.case_law_search?.state === "error" && <p className="muted small">{t.caseLawError}</p>}
                {summary.case_law_search?.state === "off" && <p className="muted small">{t.caseLawOff}</p>}
              </>
            )}
          </section>

          <section className="card stack" aria-labelledby="invl-h">
            <h2 id="invl-h" className="h-serif h-card">{t.invitesTitle}</h2>
            {invites === null ? <p className="muted">{t.loading}</p>
              : invites.length === 0 ? <p className="muted">{t.noInvites}</p> : (
                <ul className="member-list">
                  {invites.map((i) => (
                    <li key={i.id}>
                      <div className="member-main">
                        <span>{i.email}</span>
                        <span className="muted small">
                          {t.roles[i.role]} · <span className={`chip invite-${i.status}`}>{t.inviteStatuses[i.status]}</span>
                          {i.status === "open" && ` · ${t.inviteExpires}: ${fmtDate(i.expires_at, lang, false)}`}
                        </span>
                      </div>
                      {i.status === "open" && (
                        <button type="button" className="btn-link" disabled={busy}
                          onClick={() => void run(() => api.cancelInvite(i.id))}>{t.cancelInvite}</button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
          </section>
        </aside>
      </div>
    </div>
  );
}
