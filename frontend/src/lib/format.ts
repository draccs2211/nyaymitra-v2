// Server timestamps are naive UTC ISO strings (no "Z").
export function fmtDate(iso: string | null | undefined, lang: "en" | "hi", withTime = true): string {
  if (!iso) return "";
  const d = new Date(iso + (/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? "" : "Z"));
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(lang === "hi" ? "hi-IN" : "en-IN",
    withTime ? { dateStyle: "medium", timeStyle: "short" } : { dateStyle: "medium" });
}
