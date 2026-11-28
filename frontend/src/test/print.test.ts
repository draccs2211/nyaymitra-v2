import { escapeHtml, printableHtml, printDocument } from "../lib/print";

describe("printable PDF page", () => {
  it("escapes text, highlights blanks, centres the title", () => {
    const html = printableHtml({ text: "\nLEGAL NOTICE\nSharma & Sons <Ltd>\n[Opposite Party]", title: "Notice", lang: "en" });
    expect(html).toContain('<p class="doc-title">LEGAL NOTICE</p>');
    expect(html).toContain("Sharma &amp; Sons &lt;Ltd&gt;");
    expect(html).toContain("<mark>[Opposite Party]</mark>");
    expect(html).toContain("@page { size: A4");
    expect(html).not.toContain('class="banner"');
  });

  it("adds the draft banner and Hindi lang", () => {
    const html = printableHtml({ text: "कानूनी नोटिस", title: "<x>", lang: "hi", banner: "मसौदा — स्वीकृत नहीं" });
    expect(html).toContain('<html lang="hi">');
    expect(html).toContain('<p class="banner">मसौदा — स्वीकृत नहीं</p>');
    expect(html).toContain("<title>&lt;x&gt;</title>");
  });

  it("escapes quotes", () => {
    expect(escapeHtml('"a"')).toBe("&quot;a&quot;");
  });

  it("reports a blocked popup", () => {
    vi.spyOn(window, "open").mockReturnValue(null);
    expect(printDocument({ text: "x", title: "t", lang: "en" })).toBe(false);
    vi.restoreAllMocks();
  });
});
