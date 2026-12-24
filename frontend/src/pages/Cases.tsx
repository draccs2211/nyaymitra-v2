import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type CaseRow, type CaseStatus } from "../lib/api";
import { humanize } from "../lib/draft";
import { fmtDate } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { DaysLeft } from "../components/LimitationCard";

const FILTERS: Array<CaseStatus | "all"> = ["active", "closed", "archived", "all"];

/** Case-insensitive match on the title (Hindi titles compare as typed). */
export function matchesSearch(row: Pick<CaseRow, "title">, q: string): boolean {
  const needle = q.trim().toLocaleLowerCase();
  return !needle || row.title.toLocaleLowerCase().includes(needle);
}

export function Cases() {
  const { t, lang } = useI18n();
  const navigate = useNavigate();
  const [filter, setFilter] = useState<CaseStatus | "all">("active");
  const [rows, setRows] = useState<CaseRow[] | null>(null);
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);   // a second Enter/click before the re-render must not create a second case

  useEffect(() => {
    let live = true;
    setRows(null);
    setError("");   // an old filter's error does not belong to this list
    api.cases(filter).then((r) => live && setRows(r)).catch((e) => {
      if (!live) return;
      setRows([]);
      setError((e as Error).message);
    });
    return () => { live = false; };
  }, [filter]);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    if (!title.trim() || savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setError("");
    try {
      const c = await api.createCase(title.trim());
      navigate(`/cases/${c.id}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };

  const shown = (rows ?? []).filter((r) => matchesSearch(r, search));

  return (
    <div className="stack">
      <div className="row-between wrap">
        <div>
          <h1 className="h-serif h-page">{t.cases}</h1>
          <p className="muted">{t.casesHint}</p>
        </div>
        {!creating && (
          <button type="button" className="btn-primary" onClick={() => setCreating(true)}>+ {t.newCase}</button>
        )}
      </div>

      {creating && (
        <form className="card inline wrap" onSubmit={create}>
          <label htmlFor="new-case" className="sr-only">{t.caseTitle}</label>
          <input id="new-case" placeholder={t.caseTitle} maxLength={300} value={title} autoFocus
            onChange={(e) => setTitle(e.target.value)} />
          <button type="submit" className="btn-primary" disabled={saving || !title.trim()}>{t.save}</button>
          <button type="button" className="btn-link" disabled={saving} onClick={() => setCreating(false)}>{t.cancel}</button>
        </form>
      )}

      <div className="row-between wrap">
        <input type="search" className="search" aria-label={t.searchCases} placeholder={t.searchCases}
          value={search} onChange={(e) => setSearch(e.target.value)} />
        <div className="pills" role="group" aria-label={t.filter}>
          {FILTERS.map((f) => (
            <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {t.caseStatuses[f]}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="alert alert-danger" role="alert">{error}</p>}

      <section className="card list-card case-list" aria-label={t.cases}>
        {rows === null ? <p className="muted pad" style={{ minHeight: "8rem" }} aria-busy="true">{t.loading}</p>
          : shown.length === 0 ? <p className="muted pad">{rows.length === 0 ? t.noCases : t.nothingHere}</p>
            : (
              <ul className="queue">
                {shown.map((c) => (
                  <li key={c.id}>
                    <Link to={`/cases/${c.id}`} className="case-row">
                      <span className="case-row-main">
                        <span className="case-row-title">{c.title}</span>
                        <span className="inline case-row-tags">
                          {c.legal_domain && c.legal_domain !== "general" && (
                            <span className="chip">{t.domains[c.legal_domain] ?? humanize(c.legal_domain)}</span>
                          )}
                          {c.status !== "active" && <span className="chip chip-muted">{t.caseStatuses[c.status]}</span>}
                          {c.next_deadline && (
                            <span title={`${t.limitation}: ${t.articleLabel(c.next_deadline.article)}`}>
                              <DaysLeft lastDate={c.next_deadline.last_date} />
                            </span>
                          )}
                        </span>
                      </span>
                      <span className="case-row-meta">
                        <span>{t.questionsCount(c.query_count)}</span>
                        <span>{t.documentsCount(c.document_count)}</span>
                        <span className="muted small">{fmtDate(c.last_activity, lang)}</span>
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
      </section>
    </div>
  );
}
