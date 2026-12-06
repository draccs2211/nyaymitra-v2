// Server timestamps are naive UTC ISO strings (no "Z").
export function fmtDate(iso: string | null | undefined, lang: "en" | "hi", withTime = true): string {
  if (!iso) return "";
  const d = new Date(iso + (/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? "" : "Z"));
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(lang === "hi" ? "hi-IN" : "en-IN",
    withTime ? { dateStyle: "medium", timeStyle: "short" } : { dateStyle: "medium" });
}

/** Whole days from today (local) to an ISO date "YYYY-MM-DD"; negative when it has passed. */
export function daysUntil(isoDate: string, today: Date = new Date()): number {
  const [y, m, d] = isoDate.split("-").map(Number);
  const t = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((Date.UTC(y, m - 1, d) - t) / 86_400_000);
}
