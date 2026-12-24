import { useEffect, useState } from "react";
import { useI18n } from "../lib/i18n";

// Stage names from STAGES in backend/pipeline.py, in pipeline order.
export const STAGE_ORDER = ["screening", "classifying", "researching", "analysing", "drafting", "verifying"];

/** Index of the stage now running; legal-aid lookup runs between drafting and verification. */
export function stageIndex(stage: string | null): number {
  if (!stage) return 0;
  if (stage === "completed" || stage === "awaiting_approval") return STAGE_ORDER.length;
  if (stage === "finding_legal_aid") return STAGE_ORDER.indexOf("verifying");
  const i = STAGE_ORDER.indexOf(stage);
  return i < 0 ? 0 : i;
}

/** Whole seconds since `startedAt` (ms), updated every second. */
function useElapsed(startedAt: number | undefined): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (startedAt === undefined) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [startedAt]);
  return startedAt === undefined ? 0 : Math.max(0, Math.floor((now - startedAt) / 1000));
}

/** `startedAt` (Date.now() when the question was sent) adds a seconds counter and the usual wait. */
export function Progress({ stage, startedAt }: { stage: string | null; startedAt?: number }) {
  const { t } = useI18n();
  const current = stageIndex(stage);
  const elapsed = useElapsed(startedAt);
  return (
    <>
      <ol className="progress" aria-label={t.progress}>
        {STAGE_ORDER.map((s, i) => {
          const state = i < current ? "done" : i === current ? "active" : "todo";
          return (
            <li key={s} className={`step step-${state}`} aria-current={state === "active" ? "step" : undefined}>
              {state === "done" ? (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4"
                  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
              ) : (
                <span className="dot" aria-hidden="true" />
              )}
              {stage === "finding_legal_aid" && s === "verifying" ? t.stages.finding_legal_aid : t.stages[s]}
            </li>
          );
        })}
      </ol>
      {startedAt !== undefined && (
        <p className="progress-time muted small">
          {/* the counter is not announced every second; the stages above are the live region's news */}
          <span className="progress-elapsed" aria-hidden="true">{t.elapsedSeconds(elapsed)}</span>
          <span>{t.answerTimeHint}</span>
        </p>
      )}
    </>
  );
}
