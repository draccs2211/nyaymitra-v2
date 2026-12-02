import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { ScalesIcon } from "../components/Layout";
import { LangToggle } from "../components/LangToggle";
import { useI18n } from "../lib/i18n";
import { LEGAL_DOCS, type Block } from "../lib/legal";

/** Privacy Policy / Terms of Use. Public: readable before signing in (DPDP notice). */
export function Legal({ doc }: { doc: keyof typeof LEGAL_DOCS }) {
  const { t, lang } = useI18n();
  const d = LEGAL_DOCS[doc];

  const { hash } = useLocation();

  useEffect(() => {
    document.title = `${d.title} · NyayMitra`;
  }, [d.title]);

  // A link to a section ("/privacy#retention") opens at that section, otherwise at the top.
  useEffect(() => {
    const target = hash ? document.getElementById(decodeURIComponent(hash.slice(1))) : null;
    if (target) target.scrollIntoView();
    else if (typeof window.scrollTo === "function") window.scrollTo(0, 0);
  }, [doc, hash]);

  return (
    <div className="legal-page">
      <header className="topbar">
        <Link to="/" className="brand legal-brand">
          <ScalesIcon />
          <span className="brand-name">{t.appName}</span>
        </Link>
        <div className="topbar-right">
          <LangToggle />
        </div>
      </header>

      <main className="legal-main">
        <nav className="legal-tabs" aria-label={t.contents}>
          <Link to="/privacy" aria-current={doc === "privacy" ? "page" : undefined}>{t.privacyPolicy}</Link>
          <Link to="/terms" aria-current={doc === "terms" ? "page" : undefined}>{t.termsOfUse}</Link>
        </nav>

        <article className="legal-doc" lang="en">
          <h1 className="h-serif legal-title">{d.title}</h1>
          <p className="legal-status" role="note">{d.status}</p>
          {lang === "hi" && <p className="muted" lang="hi">{t.legalHindiNote}</p>}
          {d.intro.map((p, i) => <p key={i}>{p}</p>)}

          <nav className="legal-toc" aria-label={t.contents}>
            <h2 className="legal-toc-h">{t.contents}</h2>
            <ol>
              {d.sections.map((s) => <li key={s.id}><a href={`#${s.id}`}>{s.heading.replace(/^\d+\.\s*/, "")}</a></li>)}
            </ol>
          </nav>

          {d.sections.map((s) => (
            <section key={s.id} id={s.id} aria-labelledby={`${s.id}-h`}>
              <h2 id={`${s.id}-h`} className="h-serif legal-h">{s.heading}</h2>
              {s.body.map((b, i) => <LegalBlock key={i} block={b} noteLabel={t.reviewerNote} />)}
            </section>
          ))}
        </article>

        <p className="muted small legal-foot">
          <Link to="/">{t.backHome}</Link> · © {new Date().getFullYear()} {t.appName}
        </p>
      </main>
    </div>
  );
}

function LegalBlock({ block, noteLabel }: { block: Block; noteLabel: string }) {
  if (typeof block === "string") return <p>{block}</p>;
  if ("list" in block) return <ul>{block.list.map((x, i) => <li key={i}>{x}</li>)}</ul>;
  if ("note" in block) {
    return <aside className="legal-note"><strong>{noteLabel}:</strong> {block.note}</aside>;
  }
  return (
    <dl className="legal-table">
      {block.table.map(([k, v]) => (
        <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
      ))}
    </dl>
  );
}
