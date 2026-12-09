import { lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { Link } from "react-router-dom";
import type { ConstellationData, SectionRef } from "../components/Constellation";
import { IKanoonLogo } from "../components/AnswerView";
import { LangToggle } from "../components/LangToggle";
import { ScalesIcon } from "../components/Layout";
import { useI18n } from "../lib/i18n";
import { LANDING, LANDING_IMAGES, type LandingCopy } from "../lib/landing";
import "./landing.css";

// three.js loads only here, after the page itself has rendered
const Constellation = lazy(() => import("../components/Constellation").then((m) => ({ default: m.Constellation })));

const IRC = "The Industrial Relations Code, 2020";
const WAGES = "The Code on Wages, 2019";
/** Sections the example answer cites (both are in the corpus). */
const DEMO_CITES: SectionRef[] = [{ act: IRC, section: "70" }, { act: WAGES, section: "17" }];

export type DemoStage = "typing" | "searching" | "checking" | "answered";

function reducedMotion(): boolean {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

/** Public home page for signed-out visitors. */
export function Landing() {
  const { lang, t } = useI18n();
  const c = LANDING[lang];
  const [scrolled, setScrolled] = useState(false);
  const [data, setData] = useState<ConstellationData | null>(null);
  const [legendAct, setLegendAct] = useState<string | null>(null);
  const [scanAct, setScanAct] = useState<string | null>(null);
  const [stage, setStage] = useState<DemoStage>("answered");
  const [webgl, setWebgl] = useState(true);
  const anchorRef = useRef<HTMLLIElement>(null);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    let live = true;
    fetch("/data/constellation.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (live && d?.acts) setData(d); })
      .catch(() => { /* the page reads fine without the constellation */ });
    return () => { live = false; };
  }, []);

  // While the example "searches the Acts", light each Act's cluster in turn
  useEffect(() => {
    if (stage !== "searching" || !data) { setScanAct(null); return; }
    let i = 0;
    const timer = window.setInterval(() => {
      setScanAct(data.acts[i % data.acts.length].title);
      i++;
    }, 140);
    return () => window.clearInterval(timer);
  }, [stage, data]);

  const counts = useMemo(() => {
    if (!data) return null;
    const sections = data.acts.reduce((n, a) => n + a.sections.length, 0);
    return { sections: sections.toLocaleString(lang === "hi" ? "hi-IN" : "en-IN"), acts: data.acts.length };
  }, [data, lang]);

  const answered = stage === "answered";
  const activeAct = legendAct ?? scanAct ?? (answered ? IRC : null);
  const highlights = useMemo(() => (answered ? DEMO_CITES : []), [answered]);

  return (
    <div className="lp">
      <header className={scrolled ? "lp-nav lp-nav-solid" : "lp-nav"}>
        <div className="lp-wrap lp-nav-inner">
          <a href="#top" className="lp-logo"><ScalesIcon size={28} /><span>NyayMitra</span></a>
          <nav className="lp-links" aria-label={c.nav.menu}>
            <a href="#product">{c.nav.product}</a>
            <a href="#how">{c.nav.how}</a>
            <a href="#safeguards">{c.nav.safeguards}</a>
            <a href="#faq">{c.nav.faq}</a>
          </nav>
          <div className="lp-nav-actions">
            <LangToggle />
            <Link to="/login" className="lp-btn lp-btn-quiet">{c.nav.signIn}</Link>
            <Link to="/invite" className="lp-btn lp-btn-brass lp-hide-sm">{c.nav.join}</Link>
          </div>
        </div>
      </header>

      <main>
        <section className="lp-hero" id="top">
          <div className="lp-sky" aria-hidden={!data}>
            {data && webgl && (
              <Suspense fallback={null}>
                <Constellation data={data} activeAct={activeAct} highlights={highlights} anchorRef={anchorRef}
                  anchorLabel={`Industrial Relations Code 2020, ${lang === "hi" ? "धारा" : "s."}${lang === "hi" ? " " : ""}70`}
                  onReady={setWebgl}
                  describe={(act, [num, title]) =>
                    `${act.short}, ${lang === "hi" ? "धारा" : "Section"} ${num}${title ? `: ${title}` : ""}`} />
              </Suspense>
            )}
          </div>

          <div className="lp-wrap lp-hero-grid">
            <div className="lp-hero-copy">
              <h1 className="lp-display">{c.hero.title}</h1>
              {counts && <p className="lp-lead">{c.hero.lead(counts.sections, counts.acts)}</p>}
              <div className="lp-cta-row">
                <Link to="/login" className="lp-btn lp-btn-brass lp-btn-lg">{c.nav.signIn}</Link>
                <Link to="/invite" className="lp-btn lp-btn-line lp-btn-lg">{c.nav.join}</Link>
              </div>
            </div>
            <Demo c={c.demo} lang={lang} onStage={setStage} anchorRef={anchorRef} />
          </div>

          {data && (
            <div className="lp-wrap lp-legend-wrap">
              <p className="lp-hint">{c.hero.hint}</p>
              <h2 className="lp-legend-title">{c.hero.legend}</h2>
              <ul className="lp-legend">
                {data.acts.map((a) => (
                  <li key={a.title}>
                    <button type="button" aria-pressed={activeAct === a.title}
                      onMouseEnter={() => setLegendAct(a.title)} onMouseLeave={() => setLegendAct(null)}
                      onFocus={() => setLegendAct(a.title)} onBlur={() => setLegendAct(null)}
                      title={a.title}>
                      <span className="lp-legend-name">{a.short}</span>
                      <span className="lp-legend-count">
                        {c.hero.sectionsOf(a.sections.length.toLocaleString(lang === "hi" ? "hi-IN" : "en-IN"))}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <section className="lp-section lp-product" id="product">
          <div className="lp-wrap">
            <div className="lp-section-head">
              <h2 className="lp-h2">{c.product.title}</h2>
              <p className="lp-sub">{c.product.lead}</p>
            </div>
            <div className="lp-product-grid">
              <figure className="lp-shot">
                <div className="lp-shot-frame">
                  <span className="lp-shot-bar" aria-hidden="true"><i /><i /><i /></span>
                  <SlotImage src={LANDING_IMAGES.product} alt={c.product.imageAlt} className="lp-shot-img" />
                  {MARKERS.map((m, i) => (
                    <span key={i} className="lp-marker" style={{ left: `${m.x}%`, top: `${m.y}%` }} aria-hidden="true">
                      {i + 1}
                    </span>
                  ))}
                </div>
                <figcaption>{c.product.caption}</figcaption>
              </figure>
              <ol className="lp-callouts">
                {c.product.callouts.map((co, i) => (
                  <li key={co.title}>
                    <span className="lp-marker lp-marker-static" aria-hidden="true">{i + 1}</span>
                    <div>
                      <h3>{co.title}</h3>
                      <p>{co.body}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </section>

        <section className="lp-statement" aria-label={c.statement.imageAlt}>
          <SlotImage src={LANDING_IMAGES.statement} alt={c.statement.imageAlt} className="lp-bg-img" />
          <div className="lp-wrap">
            <p className="lp-statement-line">{c.statement.line}</p>
          </div>
        </section>

        <section className="lp-section" id="how">
          <div className="lp-wrap">
            <h2 className="lp-h2">{c.how.title}</h2>
            <ol className="lp-steps">
              {c.how.steps.map((s, i) => (
                <li key={s.title}>
                  <span className="lp-step-num">{(i + 1).toLocaleString(lang === "hi" ? "hi-IN" : "en-IN")}</span>
                  <h3>{s.title}</h3>
                  <p>{s.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="lp-section lp-dark lp-photo-band" id="safeguards">
          <SlotImage src={LANDING_IMAGES.safeguards} alt={c.safeguards.imageAlt} className="lp-bg-img lp-duotone" />
          <div className="lp-wrap lp-guard-grid">
            <div className="lp-section-head">
              <h2 className="lp-h2">{c.safeguards.title}</h2>
              <p className="lp-sub">{c.safeguards.lead}</p>
            </div>
            <dl className="lp-guards">
              {c.safeguards.items.map((g) => (
                <div key={g.title}>
                  <dt>{g.title}</dt>
                  <dd>{g.body}</dd>
                </div>
              ))}
            </dl>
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
          <SlotImage src={LANDING_IMAGES.cta} alt={c.cta.imageAlt} className="lp-bg-img" />
          <div className="lp-wrap lp-final-inner">
            <h2 className="lp-display lp-display-sm">{c.cta.title}</h2>
            <p className="lp-lead">{c.cta.body}</p>
            <div className="lp-cta-row">
              <Link to="/login" className="lp-btn lp-btn-brass lp-btn-lg">{c.nav.signIn}</Link>
              <Link to="/invite" className="lp-btn lp-btn-line lp-btn-lg">{c.nav.join}</Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="lp-footer">
        <div className="lp-wrap lp-footer-inner">
          <span className="lp-logo lp-logo-sm"><ScalesIcon size={22} /><span>NyayMitra</span></span>
          <p>{c.footer.note}</p>
          <div className="lp-ik">
            <span className="lp-ik-badge"><IKanoonLogo /></span>
            <p>{c.footer.caseLaw}</p>
          </div>
          <p className="lp-copy">
            <Link to="/privacy">{t.privacyPolicy}</Link> · <Link to="/terms">{t.termsOfUse}</Link> · © {new Date().getFullYear()} NyayMitra
          </p>
        </div>
      </footer>
    </div>
  );
}

/** Where the numbered markers sit on the product screenshot (percent of the image). */
const MARKERS = [{ x: 86, y: 17 }, { x: 86, y: 65 }, { x: 86, y: 85 }];

/** An image the owner supplies. If the file is missing, the slot disappears instead of showing a broken image. */
function SlotImage({ src, alt, className }: { src: string; alt: string; className: string }) {
  const [missing, setMissing] = useState(false);
  if (missing) return null;
  return <img src={src} alt={alt} className={className} loading="lazy" decoding="async" onError={() => setMissing(true)} />;
}

// ─── Hero example: one orchestrated sequence ────────────────────────────────

const TYPE_MS = 22;
type Phase = { typed: number; stage: number; summary: boolean; laws: number; missing: boolean };

function Demo({ c, lang, onStage, anchorRef }: {
  c: LandingCopy["demo"]; lang: string; onStage: (s: DemoStage) => void;
  anchorRef: RefObject<HTMLLIElement | null>;
}) {
  const full: Phase = { typed: c.question.length, stage: c.stages.length, summary: true, laws: 3, missing: true };
  const [p, setP] = useState<Phase>(full);
  const [run, setRun] = useState(0);

  useEffect(() => {
    if (reducedMotion()) {
      setP(full);
      onStage("answered");
      return;
    }
    const timers: number[] = [];
    const at = (ms: number, fn: () => void) => timers.push(window.setTimeout(fn, ms));
    setP({ typed: 0, stage: 0, summary: false, laws: 0, missing: false });
    onStage("typing");
    let t = 500;
    for (let i = 1; i <= c.question.length; i++) at(t + i * TYPE_MS, () => setP((x) => ({ ...x, typed: i })));
    t += c.question.length * TYPE_MS + 300;
    at(t, () => { setP((x) => ({ ...x, stage: 1 })); onStage("searching"); });
    at(t + 1900, () => { setP((x) => ({ ...x, stage: 2 })); onStage("checking"); });
    at(t + 2600, () => { setP((x) => ({ ...x, stage: 3, summary: true })); onStage("answered"); });
    [1, 2, 3].forEach((n) => at(t + 2900 + n * 380, () => setP((x) => ({ ...x, laws: n }))));
    at(t + 2900 + 4 * 380, () => setP((x) => ({ ...x, missing: true })));
    return () => timers.forEach(clearTimeout);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, lang]);

  const typing = p.typed < c.question.length;
  const laws: [string, boolean][] = [
    ["Industrial Relations Code, 2020, s.70", true],
    ["Code on Wages, 2019, s.17", true],
    ["Industrial Disputes Act, 1947, s.25F", false],
  ];

  return (
    <figure className="lp-demo" aria-label={c.label}>
      <div className="lp-demo-bar">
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
          <p className="lp-demo-k">{c.lawLabel}</p>
          <ul className="lp-demo-laws">
            {laws.map(([name, ok], i) => (
              <li key={name} ref={i === 0 ? anchorRef : undefined}
                className={(i < p.laws ? "show " : "") + (ok ? "ok" : "warn")}>
                <span className="lp-law">{name}</span>
                <span className="lp-law-tag">{ok ? c.found : c.flagged}</span>
              </li>
            ))}
          </ul>
          <Missing c={c} show={p.missing} />
        </div>
      </div>
    </figure>
  );
}

function Missing({ c, show }: { c: LandingCopy["demo"]; show: boolean }): ReactNode {
  return (
    <div className={show ? "lp-demo-missing show" : "lp-demo-missing"}>
      <span className="lp-demo-k">{c.missingLabel}</span>
      {c.missing.map((m) => <span key={m} className="lp-chip">{m}</span>)}
    </div>
  );
}
