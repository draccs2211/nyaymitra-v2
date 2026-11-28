// PDF export through the browser's print dialog ("Save as PDF"). Browsers shape
// Devanagari correctly (conjuncts like क्ष, श्र), which most PDF libraries don't
// without extra shaping engines.

const PLACEHOLDER = /\[([^[\]\n]{1,80})\]/g;

export function escapeHtml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

export interface PrintDoc {
  text: string;
  title: string;
  lang: "en" | "hi";
  /** Red banner line at the top, e.g. for documents that are not approved. */
  banner?: string;
}

/** Self-contained A4 HTML page for a plain-text document. First non-empty line is the title. */
export function printableHtml({ text, title, lang, banner }: PrintDoc): string {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const first = lines.findIndex((l) => l.trim());
  const body = lines.map((line, i) => {
    const html = escapeHtml(line).replace(PLACEHOLDER, (m) => `<mark>${m}</mark>`) || "&nbsp;";
    return i === first ? `<p class="doc-title">${html}</p>` : `<p>${html}</p>`;
  }).join("\n");
  const bannerHtml = banner ? `<p class="banner">${escapeHtml(banner)}</p>` : "";
  return `<!doctype html>
<html lang="${lang}">
<head>
<meta charset="utf-8">
<title>${escapeHtml(title)}</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Serif+Devanagari:wght@400;700&family=Source+Serif+4:wght@400;700&display=swap">
<style>
  @page { size: A4; margin: 25mm; }
  html, body { margin: 0; background: #fff; color: #000; }
  body { font: 12pt/1.5 "Source Serif 4", "Noto Serif Devanagari", "Nirmala UI", Mangal, serif; }
  p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
  .doc-title { text-align: center; font-weight: 700; margin-bottom: 6pt; }
  .banner { text-align: center; font-weight: 700; color: #8E2A2D; margin-bottom: 12pt; }
  mark { background: #FFF200; color: inherit; }
  @media screen { body { max-width: 160mm; margin: 24px auto; padding: 0 16px; } }
</style>
</head>
<body>
${bannerHtml}
${body}
</body>
</html>`;
}

/** Opens the document in a new window and starts printing once fonts are ready. False if a popup blocker stopped it. */
export function printDocument(doc: PrintDoc): boolean {
  const win = window.open("", "_blank");
  if (!win) return false;
  win.document.open();
  win.document.write(printableHtml(doc));
  win.document.close();
  let printed = false;
  const go = () => {
    if (printed) return;
    printed = true;
    win.focus();
    win.print();
  };
  // Wait for the stylesheet (load event), then for the web fonts; never longer than 3 s
  // (the font CDN may be unreachable — the system Devanagari font is the fallback).
  const loaded = new Promise<void>((resolve) => {
    if (win.document.readyState === "complete") resolve();
    else win.addEventListener("load", () => resolve(), { once: true });
  });
  const fontsReady = loaded.then(() => (win.document as Document & { fonts?: FontFaceSet }).fonts?.ready);
  Promise.race([fontsReady, new Promise((r) => setTimeout(r, 3000))]).then(go, go);
  return true;
}
