import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, type CaseTimeline as Timeline, type TimelineEvent, type TimelineProposal } from "../lib/api";
import { useI18n } from "../lib/i18n";
import { AiTextWarning } from "./AiTextWarning";

/** "5 Mar 2026", "March 2026" or "2026" for an ISO (possibly partial) date. */
export function fmtEventDate(date: string, lang: "en" | "hi"): string {
  const [y, m, d] = date.split("-").map(Number);
  if (!m) return String(y);
  const locale = lang === "hi" ? "hi-IN" : "en-IN";
  const when = new Date(Date.UTC(y, m - 1, d || 1));
  return d
    ? when.toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
    : when.toLocaleDateString(locale, { month: "long", year: "numeric", timeZone: "UTC" });
}

const key = (e: TimelineEvent) => `${e.date}|${e.text.trim().toLowerCase()}`;

/** Events of the proposal that the saved timeline does not have. */
export function newEvents(saved: Timeline, proposed: Timeline): TimelineEvent[] {
  const have = new Set(saved.events.map(key));
  return proposed.events.filter((e) => !have.has(key(e)));
}

function EventLine({ ev }: { ev: TimelineEvent }) {
  const { t, lang } = useI18n();
  return (
    <>
      <time dateTime={ev.date} className="timeline-date">{fmtEventDate(ev.date, lang)}</time>
      <span className="timeline-text">
        {ev.text}
        {ev.ref ? <span className="tag">{ev.ref}</span>
          : ev.source === "facts" ? <span className="tag">{t.eventSourceFacts}</span> : null}
        {ev.uncertain && <span className="tag tag-warn" title={t.checkDateTitle}>{t.checkDate}</span>}
      </span>
    </>
  );
}

export function CaseTimeline({ caseId }: { caseId: string }) {
  const { t } = useI18n();
  const [saved, setSaved] = useState<Timeline | null>(null);
  const [proposal, setProposal] = useState<TimelineProposal | null>(null);
  const [building, setBuilding] = useState(false);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);   // one save at a time, even before the disabled buttons re-render
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState({ date: "", text: "" });
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try {
      setSaved(await api.timeline(caseId));
    } catch (e) {
      setError((e as Error).message);
      setSaved((s) => s ?? { events: [] });
    }
  }, [caseId]);

  useEffect(() => { void load(); }, [load]);

  const save = async (events: TimelineEvent[]) => {
    if (busyRef.current) return false;
    busyRef.current = true;
    setBusy(true);
    setError("");
    try {
      setSaved(await api.saveTimeline(caseId, { events }));
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const build = async () => {
    setBuilding(true);
    setError("");
    try {
      setProposal(await api.buildTimeline(caseId));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBuilding(false);
    }
  };

  const startEdit = (i: number) => {
    const ev = saved!.events[i];
    setAdding(false);
    setEditing(i);
    setDraft({ date: ev.date.length === 10 ? ev.date : "", text: ev.text });
  };

  const submitEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (editing === null || !saved) return;
    const events = saved.events.map((ev, i) => i !== editing ? ev
      // a partial date stays as it is unless the lawyer picks a full one; a reviewed date is no longer uncertain
      : { ...ev, date: draft.date || ev.date, text: draft.text.trim(), uncertain: false });
    if (await save(events)) setEditing(null);
  };

  const submitAdd = async (e: FormEvent) => {
    e.preventDefault();
    if (!saved) return;
    const ok = await save([...saved.events, { date: draft.date, text: draft.text.trim(), source: "lawyer" }]);
    if (ok) {
      setAdding(false);
      setDraft({ date: "", text: "" });
    }
  };

  const remove = async (i: number) => {
    if (!saved || !window.confirm(t.confirmDeleteEvent)) return;
    await save(saved.events.filter((_, n) => n !== i));
  };

  const saveProposal = async () => {
    if (proposal && await save(proposal.timeline.events)) setProposal(null);
  };

  const added = proposal && saved ? newEvents(saved, proposal.timeline) : [];
  const form = (onSubmit: (e: FormEvent) => void, onCancel: () => void, requireDate: boolean) => (
    <form className="timeline-form inline wrap" onSubmit={(e) => void onSubmit(e)}>
      <label className="small">
        {t.eventDate}{" "}
        <input type="date" value={draft.date} required={requireDate}
          onChange={(e) => setDraft({ ...draft, date: e.target.value })} />
      </label>
      <label className="small grow">
        {t.eventText}{" "}
        <input type="text" value={draft.text} required maxLength={300}
          onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
      </label>
      <button type="submit" className="btn-secondary" disabled={busy}>{t.save}</button>
      <button type="button" className="btn-link" onClick={onCancel}>{t.cancel}</button>
    </form>
  );

  return (
    <section className="card stack" aria-labelledby="timeline-h">
      <div className="row-between wrap">
        <h2 id="timeline-h" className="h-serif h-card">{t.timeline}</h2>
        <div className="inline">
          <button type="button" className="btn-secondary" disabled={building || busy} onClick={() => void build()}>
            {building ? t.buildingTimeline : t.buildTimeline}
          </button>
          <button type="button" className="btn-link" disabled={busy}
            onClick={() => { setEditing(null); setAdding(true); setDraft({ date: "", text: "" }); }}>
            {t.addEvent}
          </button>
        </div>
      </div>
      <p className="muted small">{t.timelineHint}</p>
      {error && <p className="alert alert-danger" role="alert">{error}</p>}

      {proposal && (
        <div className="facts-proposal stack" role="region" aria-label={t.proposedEvents}>
          <strong>{t.proposedEvents}</strong>
          {added.length === 0 ? <p className="muted">{t.noNewEvents}</p> : (
            <ol className="event-timeline">
              {added.map((ev) => <li key={key(ev)}><EventLine ev={ev} /></li>)}
            </ol>
          )}
          {proposal.dropped > 0 && <p className="muted small">{t.eventsDropped(proposal.dropped)}</p>}
          {proposal.files_skipped.length > 0 && (
            <p className="alert alert-warn small">{t.filesSkipped(proposal.files_skipped.length)}</p>
          )}
          <AiTextWarning warnings={proposal.warnings} message={t.aiTextRemovedCheck} />
          <p className="muted small">{t.eventsProposalHint}</p>
          <div className="inline">
            {added.length > 0 && (
              <button type="button" className="btn-primary" disabled={busy} onClick={() => void saveProposal()}>
                {t.saveEvents}
              </button>
            )}
            <button type="button" className="btn-link" onClick={() => setProposal(null)}>{t.discard}</button>
          </div>
        </div>
      )}

      {adding && form(submitAdd, () => setAdding(false), true)}

      {saved === null ? <p className="muted" style={{ minHeight: "4.5rem" }} aria-busy="true">{t.loading}</p> : saved.events.length === 0 ? (
        <p className="muted">{t.noTimeline}</p>
      ) : (
        <ol className="event-timeline">
          {saved.events.map((ev, i) => (
            <li key={key(ev)}>
              {editing === i ? form(submitEdit, () => setEditing(null), false) : (
                <>
                  <EventLine ev={ev} />
                  <span className="timeline-actions inline">
                    <button type="button" className="btn-link small" onClick={() => startEdit(i)}>{t.edit}</button>
                    <button type="button" className="btn-link btn-link-danger small" disabled={busy}
                      onClick={() => void remove(i)}>{t.deleteFile}</button>
                  </span>
                </>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
