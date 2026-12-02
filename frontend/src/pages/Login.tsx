import { useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate } from "react-router-dom";
import { ScalesIcon } from "../components/Layout";
import { LangToggle } from "../components/LangToggle";
import { useAuth } from "../lib/auth";
import { useI18n } from "../lib/i18n";

export function Login() {
  const { t } = useI18n();
  const { user, login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to="/" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthCard title={t.welcomeBack} lead={t.signInLead}>
      <form onSubmit={submit} className="stack">
        <div className="field">
          <label htmlFor="email">{t.email}</label>
          <input id="email" type="email" autoComplete="username" required value={email}
            onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="password">{t.password}</label>
          <input id="password" type="password" autoComplete="current-password" required value={password}
            onChange={(e) => setPassword(e.target.value)} />
        </div>
        {error && <p className="alert alert-danger" role="alert">{error}</p>}
        <button type="submit" className="btn-primary btn-block" disabled={busy}>{busy ? t.loading : t.signIn}</button>
        <p className="muted small">{t.inviteOnly} <Link to="/invite">{t.acceptInvite}</Link></p>
      </form>
    </AuthCard>
  );
}

const FEATURE_ICONS = [BookIcon, ShieldCheckIcon, DocIcon, LockIcon];

/** Split page for signed-out visitors: product panel (bottle green) + the form card. */
export function AuthCard({ title, lead, children }: { title: string; lead?: string; children: ReactNode }) {
  const { t } = useI18n();
  return (
    <div className="auth-page">
      <section className="auth-hero" aria-labelledby="hero-title">
        <div className="auth-hero-inner">
          <Link to="/" className="auth-logo">
            <ScalesIcon size={34} />
            <span>{t.appName}</span>
          </Link>
          <p className="auth-eyebrow">{t.landingEyebrow}</p>
          <h2 id="hero-title" className="auth-headline">{t.landingTitle}</h2>
          <p className="auth-lead">{t.landingLead}</p>
          <ul className="auth-features">
            {t.landingFeatures.map((f, i) => {
              const Icon = FEATURE_ICONS[i % FEATURE_ICONS.length];
              return (
                <li key={f.title}>
                  <span className="auth-feature-icon"><Icon /></span>
                  <span>
                    <strong>{f.title}</strong>
                    <span>{f.body}</span>
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
        <p className="auth-note">{t.landingNote}</p>
        <span className="auth-watermark" aria-hidden="true" lang="hi">न्याय</span>
      </section>

      <main className="auth-main">
        <div className="auth-toolbar"><LangToggle light /></div>
        <div className="auth-card card">
          <h1 className="h-serif auth-title">{title}</h1>
          {lead && <p className="muted auth-sub">{lead}</p>}
          {children}
        </div>
        <p className="muted small auth-foot">
          © {new Date().getFullYear()} {t.appName} · <Link to="/privacy">{t.privacyPolicy}</Link> · <Link to="/terms">{t.termsOfUse}</Link>
        </p>
      </main>
    </div>
  );
}

function Svg({ children }: { children: ReactNode }) {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>
  );
}
function BookIcon() {
  return <Svg><path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z" /><path d="M4 19V5" /><path d="M9 7h6M9 11h6" /></Svg>;
}
function ShieldCheckIcon() {
  return <Svg><path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z" /><path d="M9 12l2 2 4-4" /></Svg>;
}
function DocIcon() {
  return <Svg><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5M9 13h6M9 17h4" /></Svg>;
}
function LockIcon() {
  return <Svg><rect x="5" y="11" width="14" height="10" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></Svg>;
}
