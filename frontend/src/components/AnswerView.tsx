import type { CaseLaw, QueryResponse, SourceDetail } from "../lib/api";
import { CARD_HEADINGS, inlineBold, parseAnswer } from "../lib/answer";
import { humanize } from "../lib/draft";
import { useI18n } from "../lib/i18n";

function Inline({ text }: { text: string }) {
  return <>{inlineBold(text).map(([s, bold], i) => (bold ? <strong key={i}>{s}</strong> : <span key={i}>{s}</span>))}</>;
}

export function AnswerView({ result, question }: { result: QueryResponse; question?: string }) {
  const { t } = useI18n();
  // A translated or shortened answer has these headings in its text but no structured fields: keep them there
  const hasCards = [result.missing_facts, result.uncertainties, result.questions_for_lawyer].some((x) => x.length > 0);
  const sections = parseAnswer(result.response)
    .filter((s) => !(hasCards && s.heading && CARD_HEADINGS.has(s.heading)));
  const cards: Array<[string, string[], string]> = [
    [t.missing, result.missing_facts, "card-amber"],
    [t.uncertain, result.uncertainties, "card-slate"],
    [t.questions, result.questions_for_lawyer, "card-slate"],
  ];

  return (
    <article className="card answer">
      {question && (
        <header className="answer-q">
          <span className="eyebrow">{t.youAsked}</span>
          <p>{question}</p>
        </header>
      )}
      {!result.support_reply && (
        <div className="chips">
          <span className="chip">{t.area}: {t.domains[result.legal_domain || "general"] ?? humanize(result.legal_domain)}</span>
          {result.approval_status === "pending" && <span className="chip chip-amber">{t.statuses.pending}</span>}
          {result.approval_status === "approved" && <span className="chip chip-ok">{t.statuses.approved}</span>}
        </div>
      )}

      {result.is_emergency && !result.support_reply && (
        <div className="alert alert-danger" role="alert">
          <strong>{t.emergency}{result.urgency_level ? ` (${result.urgency_level})` : ""}</strong>
        </div>
      )}

      {result.unverified_citations.length > 0 && (
        <div className="alert alert-danger" role="alert">
          {t.unverified} <span className="mono">{result.unverified_citations.join("; ")}</span>
        </div>
      )}

      {sections.map((s, i) => (
        <section key={i} className={i === 0 ? "answer-lead" : undefined}>
          {s.heading && <h2 className="answer-h">{s.heading}</h2>}
          {s.kind === "bullets" && <ul>{s.items.map((it, j) => <li key={j}><Inline text={it} /></li>)}</ul>}
          {s.kind === "numbered" && <ol>{s.items.map((it, j) => <li key={j}><Inline text={it} /></li>)}</ol>}
          {s.kind === "text" && s.items.map((it, j) => <p key={j}><Inline text={it} /></p>)}
        </section>
      ))}

      {cards.some(([, items]) => items.length > 0) && (
        <div className="card-grid">
          {cards.filter(([, items]) => items.length > 0).map(([title, items, cls]) => (
            <div key={title} className={`subcard ${cls}`}>
              <h3>{title}{cls === "card-amber" ? ` (${items.length})` : ""}</h3>
              <ul>{items.map((it, j) => <li key={j}>{it}</li>)}</ul>
            </div>
          ))}
        </div>
      )}
    </article>
  );
}

// Indian Kanoon's API terms: their "powered by IKanoon" logo on top of their results, whole,
// unaltered and not resized (official files from api.indiankanoon.org/terms/, shown at their own size).
export function IKanoonLogo() {
  const { t } = useI18n();
  return (
    <picture className="ik-logo">
      <source media="(max-width: 640px)" srcSet="/images/ikanoon/ikanoon_mobile_powered_transparent.png"
        width={28} height={42} />
      <img src="/images/ikanoon/ikanoon6_powered_transparent.png" width={150} height={61} alt={t.poweredBy} />
    </picture>
  );
}

export function CaseLawList({ cases }: { cases: CaseLaw[] }) {
  const { t } = useI18n();
  if (!cases.length) return null;
  return (
    <section className="case-law" aria-label={t.caseLaw}>
      <IKanoonLogo />
      <p className="label-strong">{t.caseLaw}</p>
      <ul className="source-list">
        {cases.map((c) => (
          <li key={c.url} className="case-law-item">
            <a href={c.url} target="_blank" rel="noopener noreferrer">{c.title || c.url}</a>
            {(c.court || c.date) && <span className="muted small"> · {[c.court, c.date].filter(Boolean).join(", ")}</span>}
            {c.snippet && (
              <p className="case-law-snippet small">
                <span className="muted">{t.caseLawSnippet}: </span>{c.snippet}
              </p>
            )}
          </li>
        ))}
      </ul>
      <p className="muted small">{t.caseLawNote}</p>
    </section>
  );
}

/** One source with what NyayMitra's copy says about it: title, status notes, opening words, where the text is from. */
export function SourceCard({ card }: { card: SourceDetail }) {
  const { t } = useI18n();
  const where = /^[A-Za-z]/.test(card.section) ? card.section : `${t.sourceSection} ${card.section}`;
  const tags = [
    card.jurisdiction && card.jurisdiction !== "IN" ? t.sourceOnly(card.jurisdiction.replace(/^IN-/, "")) : "",
    card.repealed_by || card.repealed_from ? t.sourceRepealed(card.repealed_by, card.repealed_from) : "",
    card.kind === "summary" ? t.sourceSummary : card.kind === "old_ipc" ? t.sourceOldIpc : "",
  ].filter(Boolean);
  return (
    <li className="source-card">
      <p className="source-head">{card.section ? `${card.act} — ${where}` : card.label}</p>
      {card.title && <p className="source-title">{card.title}</p>}
      {tags.length > 0 && <p className="source-tags">{tags.map((x) => <span key={x} className="source-tag">{x}</span>)}</p>}
      {card.notes.map((n) => <p key={n} className="source-note" role="note">{n}</p>)}
      {card.excerpt && <blockquote className="source-excerpt">{card.excerpt}</blockquote>}
      {card.version && <p className="muted small">{t.sourceVersion}: {card.version}</p>}
    </li>
  );
}

export function SourcesPanel({ result }: { result: QueryResponse }) {
  const { t } = useI18n();
  const degraded = Object.entries(result.source_status).filter(([, v]) => v !== "ok");
  const cards = new Map((result.source_details ?? []).map((c) => [c.label, c]));
  return (
    <section className="card">
      <h2 className="h-serif h-small">{t.sources}</h2>
      {result.sources.length ? (
        <ul className="source-list">{result.sources.map((s, i) => {
          const card = cards.get(s);
          return card ? <SourceCard key={i} card={card} /> : <li key={i}>{s}</li>;
        })}</ul>
      ) : (
        <p className="muted">{t.noSources}</p>
      )}
      <CaseLawList cases={result.case_law ?? []} />
      {(result.case_documents ?? []).length > 0 && (
        <div className="case-docs-used">
          <p className="label-strong">{t.caseDocsUsed}</p>
          <ul className="source-list">{result.case_documents!.map((s, i) => <li key={i}>{s}</li>)}</ul>
        </div>
      )}
      {degraded.map(([name, v]) => (
        <p key={name} className="muted small">{name.replace(/_/g, " ")}: {t.sourceStatus[v] ?? v}</p>
      ))}
    </section>
  );
}
