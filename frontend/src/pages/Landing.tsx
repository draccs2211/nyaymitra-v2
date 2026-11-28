import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { LangToggle } from "../components/LangToggle";
import { ScalesIcon } from "../components/Layout";
import { useI18n } from "../lib/i18n";
import { ACTS, LANDING, type LandingCopy } from "../lib/landing";
import "./landing.css";

/** Public home page for signed-out visitors. */
export function Landing() {
  const { lang } = useI18n();
  const c = LANDING[lang];
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <div className="lp">
      <header className={scrolled ? "lp-nav lp-nav-solid" : "lp-nav"}>
        <div className="lp-wrap lp-nav-inner">
          <a href="#top" className="lp-logo"><ScalesIcon size={30} /><span>NyayMitra</span></a>
          <nav className="lp-links" aria-label={c.nav.menu}>
            <a href="#product">{c.nav.product}</a>
            <a href="#how">{c.nav.how}</a>
            <a href="#safeguards">{c.nav.safeguards}</a>
            <a href="#faq">{c.nav.faq}</a>
          </nav>
          <div className="lp-nav-actions">
            <LangToggle />
            <Link to="/login" className="lp-btn lp-btn-ghost">{c.nav.signIn}</Link>
            <Link to="/invite" className="lp-btn lp-btn-gold lp-hide-sm">{c.nav.join}</Link>
          </div>
        </div>
      </header>

      <main>
        <section className="lp-hero" id="top">
          <div className="lp-wrap lp-hero-grid">
            <div className="lp-hero-copy">
              <p className="lp-eyebrow">{c.hero.eyebrow}</p>
              <h1 className="lp-display">
                {c.hero.titleA}<em>{c.hero.titleEm}</em>{c.hero.titleB}
              </h1>
              <p className="lp-lead">{c.hero.lead}</p>
              <div className="lp-cta-row">
                <Link to="/login" className="lp-btn lp-btn-gold lp-btn-lg">{c.nav.signIn}</Link>
                <Link to="/invite" className="lp-btn lp-btn-outline lp-btn-lg">{c.nav.join}</Link>
              </div>
              <p className="lp-langs" lang="hi">{c.hero.langs}</p>
            </div>
            <Demo c={c.demo} lang={lang} />
          </div>
        </section>

        <section className="lp-acts" aria-label={c.acts.label}>
          <p className="lp-acts-label">{c.acts.label}</p>
          <div className="lp-marquee">
            <ul className="lp-marquee-track">
              {[...ACTS, ...ACTS].map((a, i) => (
                <li key={i} aria-hidden={i >= ACTS.length ? true : undefined}>{a}</li>
              ))}
            </ul>
          </div>
        </section>

        <section className="lp-section" id="product">
          <div className="lp-wrap">
            <h2 className="lp-h2 lp-h2-wide">{c.features.title}</h2>
            <div className="lp-features">
              {c.features.items.map((f, i) => (
                <article key={f.title} className={i % 2 ? "lp-feature lp-feature-flip" : "lp-feature"}>
                  <div className="lp-feature-copy">
                    <p className="lp-kicker">{f.kicker}</p>
                    <h3 className="lp-h3">{f.title}</h3>
                    <p className="lp-body">{f.body}</p>
                  </div>
                  <div className="lp-feature-visual" aria-hidden="true">
                    {i === 0 && <SourcesVignette c={c} />}
                    {i === 1 && <FactsVignette c={c} />}
                    {i === 2 && <DraftVignette c={c} lang={lang} />}
                  </div>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="lp-section lp-how" id="how">
          <div className="lp-wrap">
            <h2 className="lp-h2">{c.how.title}</h2>
            <p className="lp-sub">{c.how.lead}</p>
            <ol className="lp-steps">
              {c.how.steps.map((s, i) => (
                <li key={s.title}>
                  <span className="lp-step-num">{i + 1}</span>
                  <h3>{s.title}</h3>
                  <p>{s.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="lp-section lp-dark" id="safeguards">
          <div className="lp-wrap">
            <h2 className="lp-h2">{c.safeguards.title}</h2>
            <p className="lp-sub">{c.safeguards.lead}</p>
            <ul className="lp-guards">
              {c.safeguards.items.map((g, i) => (
                <li key={g.title}>
                  <span className="lp-guard-icon">{GUARD_ICONS[i % GUARD_ICONS.length]}</span>
                  <h3>{g.title}</h3>
                  <p>{g.body}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="lp-section">
          <div className="lp-wrap">
            <h2 className="lp-h2">{c.roles.title}</h2>
            <div className="lp-roles">
              {c.roles.items.map((r) => (
                <div key={r.title} className="lp-role">
                  <h3>{r.title}</h3>
                  <p>{r.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="lp-section lp-faq-band" id="faq">
          <div className="lp-wrap lp-faq-grid">
            <h2 className="lp-h2">{c.faq.title}</h2>
            <div className="lp-faq">
              {c.faq.items.map((f, i) => (
                <details key={f.q} open={i === 0}>
                  <summary>{f.q}<span className="lp-plus" aria-hidden="true" /></summary>
                  <p>{f.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section className="lp-final">
          <div className="lp-wrap lp-final-inner">
            <h2 className="lp-display lp-display-sm">{c.cta.title}</h2>
            <p className="lp-lead">{c.cta.body}</p>
            <div className="lp-cta-row">
              <Link to="/login" className="lp-btn lp-btn-gold lp-btn-lg">{c.nav.signIn}</Link>
              <Link to="/invite" className="lp-btn lp-btn-outline lp-btn-lg">{c.nav.join}</Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="lp-footer">
        <div className="lp-wrap lp-footer-inner">
          <span className="lp-logo lp-logo-sm"><ScalesIcon size={22} /><span>NyayMitra</span></span>
          <p>{c.footer.note}</p>
          <p className="lp-copy">© {new Date().getFullYear()} NyayMitra</p>
        </div>
      </footer>
    </div>
  );
}

// ─── Hero demo: one orchestrated sequence ────────────────────────────────────

const TYPE_MS = 22;
type Phase = { typed: number; stage: number; summary: boolean; laws: number; missing: boolean };

function reducedMotion(): boolean {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

function Demo({ c, lang }: { c: LandingCopy["demo"]; lang: string }) {
  const full: Phase = { typed: c.question.length, stage: c.stages.length, summary: true, laws: 3, missing: true };
  const [p, setP] = useState<Phase>(full);
  const [run, setRun] = useState(0);

  useEffect(() => {
    if (reducedMotion()) {
      setP(full);
      return;
    }
    const timers: number[] = [];
    const at = (ms: number, fn: () => void) => timers.push(window.setTimeout(fn, ms));
    setP({ typed: 0, stage: 0, summary: false, laws: 0, missing: false });
    let t = 350;
    for (let i = 1; i <= c.question.length; i++) {
      at(t + i * TYPE_MS, () => setP((x) => ({ ...x, typed: i })));
    }
    t += c.question.length * TYPE_MS + 300;
    c.stages.forEach((_, i) => at(t + i * 650, () => setP((x) => ({ ...x, stage: i + 1 }))));
    t += c.stages.length * 650 + 150;
    at(t, () => setP((x) => ({ ...x, summary: true })));
    [1, 2, 3].forEach((n) => at(t + 500 + n * 420, () => setP((x) => ({ ...x, laws: n }))));
    at(t + 500 + 4 * 420, () => setP((x) => ({ ...x, missing: true })));
    return () => timers.forEach(clearTimeout);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, lang]);

  const typing = p.typed < c.question.length;
  const laws: [string, boolean][] = [
    ["Industrial Relations Code, 2020 · s.70", true],
    ["Code on Wages, 2019 · s.17", true],
    ["Industrial Disputes Act, 1947 · s.25F", false],
  ];

  return (
    <figure className="lp-demo" aria-label={c.label}>
      <div className="lp-demo-bar">
        <span className="lp-demo-dots" aria-hidden="true"><i /><i /><i /></span>
        <span className="lp-demo-label">{c.label}</span>
        <button type="button" className="lp-replay" onClick={() => setRun((r) => r + 1)}>{c.replay}</button>
      </div>
      <div className="lp-demo-body">
        <p className="lp-demo-q">
          {c.question.slice(0, p.typed)}
          {typing && <span className="lp-caret" aria-hidden="true" />}
        </p>
        <ol className="lp-demo-stages">
          {c.stages.map((s, i) => (
            <li key={s} className={i < p.stage ? "done" : i === p.stage && !typing ? "active" : ""}>
              <span className="lp-tick" aria-hidden="true" />{s}
            </li>
          ))}
        </ol>
        <div className={p.summary ? "lp-demo-answer show" : "lp-demo-answer"}>
          <p className="lp-demo-k">{c.summaryLabel}</p>
          <p className="lp-demo-summary">{c.summary}</p>
          <p className="lp-demo-k">{c.lawLabel}</p>
          <ul className="lp-demo-laws">
            {laws.map(([name, ok], i) => (
              <li key={name} className={(i < p.laws ? "show " : "") + (ok ? "ok" : "warn")}>
                <span className="lp-law">{name}</span>
                <span className="lp-law-tag">{ok ? c.found : c.flagged}</span>
              </li>
            ))}
          </ul>
          <div className={p.missing ? "lp-demo-missing show" : "lp-demo-missing"}>
            <span className="lp-demo-k">{c.missingLabel}</span>
            {c.missing.map((m) => <span key={m} className="lp-chip">{m}</span>)}
          </div>
        </div>
      </div>
    </figure>
  );
}

// ─── Feature vignettes (illustrations built from the product's own UI) ───────

function Vignette({ title, children, badge }: { title: string; children: ReactNode; badge?: ReactNode }) {
  return (
    <div className="lp-vig">
      <div className="lp-vig-head"><span>{title}</span>{badge}</div>
      {children}
    </div>
  );
}

function SourcesVignette({ c }: { c: LandingCopy }) {
  return (
    <Vignette title={c.features.sources.title}>
      <ul className="lp-vig-sources">
        {c.features.sources.rows.map((r) => (
          <li key={r}><span className="lp-vig-check" />{r}</li>
        ))}
      </ul>
      {/* exact text, data/legal_corpus/industrial_relations_code_2020.md, Section 70(a) */}
      <blockquote className="lp-vig-quote">
        “…the worker has been given one month's notice in writing indicating the reasons for retrenchment…”
        <cite>Industrial Relations Code, 2020 · s.70(a)</cite>
      </blockquote>
    </Vignette>
  );
}

function FactsVignette({ c }: { c: LandingCopy }) {
  const f = c.features.facts;
  return (
    <Vignette title={f.title}>
      <div className="lp-vig-correct">
        <span className="lp-vig-note">{f.corrected}</span>
        <span><s>{f.old}</s> <strong>{f.now}</strong></span>
      </div>
      <ul className="lp-vig-facts">{f.rows.map((r) => <li key={r}>{r}</li>)}</ul>
    </Vignette>
  );
}

function DraftVignette({ c, lang }: { c: LandingCopy; lang: string }) {
  const d = c.features.draft;
  return (
    <Vignette title={d.title} badge={<span className="lp-stamp">{d.approved}</span>}>
      <div className="lp-vig-paper" lang={lang}>
        <p className="lp-vig-paper-title">LEGAL NOTICE · कानूनी नोटिस</p>
        <p>To, The Managing Director, ABC Industries, <mark>Plot 14, Panki Industrial Area, Kanpur</mark></p>
        <p>My client was employed with you from <mark>3 January 2024</mark> and rendered continuous service…</p>
      </div>
      <div className="lp-vig-foot">
        <span>{d.blanks}</span>
        <span className="lp-vig-dl"><b>{d.word}</b><b>{d.pdf}</b></span>
      </div>
    </Vignette>
  );
}

// ─── Icons ───────────────────────────────────────────────────────────────────

function G({ children }: { children: ReactNode }) {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>
  );
}

const GUARD_ICONS = [
  <G key="a"><path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z" /><path d="M9 12l2 2 4-4" /></G>,
  <G key="b"><path d="M12 4v16M5 8h14" /><path d="M7 8l-3 6a3 3 0 0 0 6 0zM17 8l-3 6a3 3 0 0 0 6 0z" /></G>,
  <G key="c"><circle cx="9" cy="8" r="3.5" /><path d="M3 20a6 6 0 0 1 12 0" /><path d="M16 11l2 2 4-4" /></G>,
  <G key="d"><ellipse cx="12" cy="6" rx="7" ry="3" /><path d="M5 6v6c0 1.7 3.1 3 7 3s7-1.3 7-3V6" /><path d="M5 12v6c0 1.7 3.1 3 7 3" /></G>,
  <G key="e"><rect x="5" y="11" width="14" height="10" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></G>,
  <G key="f"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5M9 13h6M9 17h4" /></G>,
];
