import { Suspense, useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useI18n } from "../lib/i18n";
import { LangToggle } from "./LangToggle";

export const BADGE_REFRESH_MS = 60_000;

/** Shown while a page's code loads; the height keeps the footer and side menu from jumping. */
export function RouteFallback() {
  const { t } = useI18n();
  return <div className="route-loading" aria-busy="true"><p className="muted pad">{t.loading}</p></div>;
}

export function Layout() {
  const { t } = useI18n();
  const { user, logout } = useAuth();
  const [pending, setPending] = useState<number | null>(null);
  const location = useLocation();

  // The badge needs the whole pending list, so it is not fetched on every page change: once at the
  // start, when the review queue is opened or left (a decision there changes the count), and every minute.
  const onReview = location.pathname.startsWith("/review");
  useEffect(() => {
    api.approvals("pending").then((rows) => setPending(rows.length)).catch(() => setPending(null));
  }, [onReview]);
  useEffect(() => {
    const id = setInterval(() => {
      if (document.visibilityState === "hidden") return;
      api.approvals("pending").then((rows) => setPending(rows.length)).catch(() => undefined);
    }, BADGE_REFRESH_MS);
    return () => clearInterval(id);
  }, []);

  const initials = (user?.name ?? "")
    .split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("");

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <ScalesIcon />
          <span className="brand-name">{t.appName}</span>
        </div>
        <div className="topbar-right">
          <LangToggle />
          <span className="avatar" title={user?.name} aria-hidden="true">{initials}</span>
          <button type="button" className="btn-ghost-dark" onClick={() => void logout()}>{t.signOut}</button>
        </div>
      </header>
      <div className="shell">
        <nav className="sidenav" aria-label={t.mainNav}>
          <NavLink to="/" end className="navlink"><SearchIcon />{t.research}</NavLink>
          <NavLink to="/cases" className="navlink"><FolderIcon />{t.cases}</NavLink>
          <NavLink to="/review" className="navlink">
            <CheckIcon />{t.review}
            {pending ? <span className="badge" aria-label={`${pending}`}>{pending}</span> : null}
          </NavLink>
          {user?.role === "admin" && user.firm_id && (
            <NavLink to="/firm" className="navlink"><PeopleIcon />{t.firm}</NavLink>
          )}
          <p className="sidenav-foot small">
            <Link to="/privacy">{t.privacyPolicy}</Link><br /><Link to="/terms">{t.termsOfUse}</Link>
          </p>
        </nav>
        <main className="content">
          <Suspense fallback={<RouteFallback />}><Outlet /></Suspense>
        </main>
      </div>
    </div>
  );
}

export function ScalesIcon({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="#CFAE72" strokeWidth="1.6"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3v18" /><path d="M5 21h14" /><path d="M4 7h16" />
      <path d="M7 7l-3 7a3 3 0 0 0 6 0z" /><path d="M17 7l-3 7a3 3 0 0 0 6 0z" />
    </svg>
  );
}

function SearchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
  );
}

function FolderIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
    </svg>
  );
}

function PeopleIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="9" cy="8" r="3.5" /><path d="M2.5 20a6.5 6.5 0 0 1 13 0" />
      <path d="M16 4.5a3.5 3.5 0 0 1 0 7" /><path d="M18 14a6 6 0 0 1 3.5 6" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 11l3 3 8-8" /><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9" />
    </svg>
  );
}
