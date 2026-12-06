import { useState } from "react";
import { FACT_CATEGORIES, type CaseFacts, type FactCategory, type FactItem } from "../lib/api";
import { useI18n } from "../lib/i18n";

export const EMPTY_FACTS: CaseFacts = { summary: "", items: [] };

/** Normalise a (possibly partial) facts payload from the API. */
export function toFacts(f: Partial<CaseFacts> | null | undefined): CaseFacts {
  return { summary: f?.summary ?? "", items: f?.items ?? [] };
}

/** Items grouped by category, in the fixed category order. */
export function groupFacts(items: FactItem[]): [FactCategory, FactItem[]][] {
  return FACT_CATEGORIES
    .map((c) => [c, items.filter((i) => i.category === c)] as [FactCategory, FactItem[]])
    .filter(([, list]) => list.length > 0);
}

/**
 * Items the lawyer changed or added are marked source "lawyer", so the facts
 * agent keeps them unless a later message explicitly corrects them.
 */
export function markEdited(before: FactItem[], after: FactItem[]): FactItem[] {
  const original = new Set(before.map((i) => `${i.category}\u0000${i.text}`));
  return after
    .map((i) => ({ ...i, text: i.text.trim() }))
    .filter((i) => i.text)
    .map((i) => (original.has(`${i.category}\u0000${i.text}`) ? i : { ...i, source: "lawyer" as const }));
}

interface Props {
  facts: CaseFacts;
  changes?: string[];
  status?: string;
  /** Omit for a read-only panel (e.g. in review). */
  onSave?: (f: CaseFacts) => Promise<void>;
}

export function FactsPanel({ facts, changes = [], status = "", onSave }: Props) {
  const { t } = useI18n();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<FactItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  const startEdit = () => {
    setDraft(facts.items.map((i) => ({ ...i })));
    setError("");
    setSaved(false);
    setEditing(true);
  };

  const update = (n: number, patch: Partial<FactItem>) =>
    setDraft((d) => d.map((item, i) => (i === n ? { ...item, ...patch } : item)));

  const save = async () => {
    if (!onSave) return;
    setBusy(true);
    setError("");
    try {
      await onSave({ summary: facts.summary, items: markEdited(facts.items, draft) });
      setEditing(false);
      setSaved(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card stack facts" aria-labelledby="facts-h">
      <div className="row-between">
        <h2 id="facts-h" className="h-serif h-card">{t.factsTitle}</h2>
        {onSave && !editing && (
          <button type="button" className="btn-link" onClick={startEdit}>{t.edit}</button>
        )}
      </div>
      {onSave && <p className="muted small">{t.factsHint}</p>}
      {status === "unavailable" && <p className="alert alert-warn small">{t.factsUnavailable}</p>}
      {changes.length > 0 && !editing && (
        <div className="facts-changes" role="status">
          <span className="label-strong small">{t.factsChanged}:</span>
          <ul>{changes.map((c, i) => <li key={i}>{c}</li>)}</ul>
        </div>
      )}

      {editing ? (
        <div className="stack">
          {draft.map((item, n) => (
            <div className="fact-edit" key={n}>
              <select aria-label={t.factCategory} value={item.category}
                onChange={(e) => update(n, { category: e.target.value as FactCategory })}>
                {FACT_CATEGORIES.map((c) => <option key={c} value={c}>{t.factCategories[c]}</option>)}
              </select>
              <input aria-label={t.factText} value={item.text} maxLength={300}
                onChange={(e) => update(n, { text: e.target.value })} />
              <button type="button" className="btn-link" onClick={() => setDraft((d) => d.filter((_, i) => i !== n))}>
                {t.removeFact}
              </button>
            </div>
          ))}
          <div className="inline">
            <button type="button" className="btn-link" disabled={draft.length >= 40}
              onClick={() => setDraft((d) => [...d, { category: "other", text: "", source: "lawyer" }])}>
              + {t.addFact}
            </button>
          </div>
          {error && <p className="alert alert-danger" role="alert">{error}</p>}
          <div className="inline">
            <button type="button" className="btn-primary" disabled={busy} onClick={() => void save()}>{t.save}</button>
            <button type="button" className="btn-link" onClick={() => setEditing(false)}>{t.cancel}</button>
          </div>
        </div>
      ) : facts.items.length === 0 ? (
        <p className="muted">{t.factsEmpty}</p>
      ) : (
        <>
          {facts.summary && <p className="facts-summary">{facts.summary}</p>}
          <dl className="facts-list">
            {groupFacts(facts.items).map(([cat, list]) => (
              <div key={cat} className="facts-group">
                <dt>{t.factCategories[cat]}</dt>
                {list.map((item, i) => (
                  <dd key={i}>
                    {item.text}
                    {item.source === "lawyer" && <span className="tag">{t.factsByYou}</span>}
                    {item.source === "document" && <span className="tag">{item.ref || t.fromDocument}</span>}
                  </dd>
                ))}
              </div>
            ))}
          </dl>
        </>
      )}
      {saved && !editing && <p className="muted small" role="status">{t.saved}</p>}
    </section>
  );
}
