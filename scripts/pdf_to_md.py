"""Convert an India Code Act PDF into the section-wise .md format used by data/legal_corpus.

Usage: python scripts/pdf_to_md.py <pdf> <out.md> --act "..." --domain criminal --source-url URL --date 2023-12-25 [--jurisdiction IN]
Prints a validation report: sections parsed vs sections listed in the Act's own arrangement-of-sections.
"""
import argparse, os, re, subprocess, sys

# Amended sections start "[3. Title.—" (footnote number on a superscript line above) and a title
# can close an amendment bracket: "22. Powers of 2[Lok Adalat or Permanent Lok Adalat.]—" (LSA 1987)
SEC = re.compile(r"^\s{0,12}(?:\d{0,2}\[)?(\d{1,3}[A-Z]{0,2})\.\s+(.{3,250}?)\.\]?\s?[—–-]\s*(.*)$")
ARR = re.compile(r"^\s{0,12}(?:\d{0,2}\[)?(\d{1,3}[A-Z]{0,2})\.\s+([A-Z].{2,250})$")
MARK = re.compile(r"\d{0,2}\[|\]")          # amendment markers, removed from titles only
HEADING = re.compile(r"[A-Z][A-Z0-9 ,.'’\-—–()]{2,78}")   # all-caps Part / Chapter headings
SCHED = re.compile(r"^\s*(THE\s+)?(FIRST\s+|SECOND\s+|THIRD\s+)?SCHEDULE\b")
ARR_LIST = re.compile(r"^\s{0,12}(?:\d{0,2}\[)?(\d{1,3}[A-Z]{0,2})\.\s*([A-Z“\"].{1,250})$")
# repealed stub with its old title in brackets: number, old title, rest of the line
STUB = re.compile(r"^\s{0,12}(\d{1,3}[A-Z]{0,2})\.\s*\[(.{3,250}?)(?:\]\s*(.*))?$")
SEC_NO_STOP = re.compile(r"^\s{0,12}(?:\d{0,2}\[)?(\d{1,3}[A-Z]{0,2})\.\s*([A-Z\u201c\"].{2,250}?)\]?[\u2014\u2013]\s*(.*)$")

def _title_key(title):
    return re.sub(r"[^a-z0-9 ]", "", MARK.sub("", title).lower()).strip()

FOOTNOTE = re.compile(r"\b(Subs|Ins|Rep|Omitted)\.|\bw\.e\.f\.|\bibid\b|\bby Act \d")
NOISE = {"e", "od", "ac", "di", "in", "dia", "ndia", "code", "i", "n", "d", "a", "c", "o"}

def key(n):
    m = re.match(r"(\d+)([A-Z]*)", n)
    return int(m.group(1)), m.group(2)

def clean_lines(text, quote_bars=False):
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            out.append("")
            continue
        if s.lower() in NOISE or re.fullmatch(r"\d{1,3}", s):  # watermark bits, page numbers
            continue
        # some prints use U+2015 (horizontal bar) for the heading dash (Special Marriage Act 1954);
        # others use it as an opening quote with U+2016 as the closing one (IT Act 2000 on India Code)
        if quote_bars:
            ln = ln.replace("\u2015", "\u201c").replace("\u2016", "\u201d")
        out.append(re.sub(r"\s+(od|aC|di)$", "", ln.rstrip()).replace("―", "—"))
    return out

def read_lines(pdf, colon_headings=False, quote_bars=False, no_diagonal=False):
    """pdftotext -layout text of `pdf`, cleaned, with wrapped section headings joined.
    colon_headings: the print writes 'N. Title : text' (a state gazette reprint) -> 'N. Title.—text'."""
    exe = os.environ.get("PDFTOTEXT", "pdftotext")
    # explicit UTF-8: with the Windows default code page a decode error silently yields stdout=None
    # no_diagonal: drop the diagonal "IndiaCode" watermark that some India Code prints carry in their
    # text layer (Guardians and Wards Act 1890, SC/ST Act 1989, HAMA 1956: fragments before headings)
    args = [exe, "-layout"] + (["-nodiag"] if no_diagonal else []) + ["-enc", "UTF-8", pdf, "-"]
    raw = subprocess.run(args, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", check=True).stdout
    lines = clean_lines(raw, quote_bars)
    # "3 [4A. Power ..." (space before the amendment bracket, GWA 1890) and "4.Over riding ..."
    # (no space after the number, HAMA 1956) -> the usual heading shape
    lines = [re.sub(r"^(\s{0,12}\d{1,2}) \[(?=\d{1,3}[A-Z]{0,2}\.\s)", r"\1[", ln) for ln in lines]
    lines = [re.sub(r"^(\s{0,12}(?:\d{0,2}\[)?\d{1,3}[A-Z]{0,2}\.)(?=[A-Z][a-z]|[\u201c\u2018])", r"\1 ", ln) for ln in lines]
    if colon_headings:
        lines = [re.sub(r"^(\s{0,12}\d{1,3}[A-Z]{0,2}\.\s+[A-Z][^:]{2,150}?)\s+:\s+", r"\1.—", ln)
                 for ln in lines]
    # join section headings whose title wraps onto the next line
    WRAP2 = re.compile(r"^[^\n]{0,250}?\.\s?[\u2014\u2013-]")
    merged, i = [], 0
    while i < len(lines):
        ln = lines[i]
        j = i + 1
        while j < len(lines) and not lines[j].strip() and j - i < 8:
            j += 1
        nxt = lines[j] if j < len(lines) else ""
        # a page footnote ("2. Ins. by s. 52, ibid. (w.e.f. 1-2-1977).") is not a wrapped heading,
        # even when the next line is one (CPC: it swallowed "[8. One person may sue ...")
        if (ARR.match(ln) and not SEC.match(ln) and not FOOTNOTE.search(ln) and nxt.strip()
                and not re.match(r"^\s{0,12}\d{1,3}[A-Z]{0,2}\.\s", nxt)
                and WRAP2.match(nxt.strip()) and SEC.match(ln.rstrip() + " " + nxt.strip())):
            merged.append(ln.rstrip() + " " + nxt.strip())
            i = j + 1
        else:
            merged.append(ln)
            i += 1
    lines = merged
    return lines

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("out")
    ap.add_argument("--act", required=True); ap.add_argument("--domain", required=True)
    ap.add_argument("--source-url", required=True); ap.add_argument("--date", required=True)
    ap.add_argument("--jurisdiction", default="IN")
    ap.add_argument("--source-name", default="India Code (official text)")
    ap.add_argument("--colon-headings", action="store_true", help="headings written 'N. Title : text'")
    ap.add_argument("--quote-bars", action="store_true", help="\u2015 and \u2016 are quote marks, not dashes")
    ap.add_argument("--no-diagonal", action="store_true", help="discard diagonal (watermark) text")
    a = ap.parse_args()
    lines = read_lines(a.pdf, a.colon_headings, a.quote_bars, a.no_diagonal)

    # expected sections = arrangement list (appears before the first body section)
    body_start = next((i for i, ln in enumerate(lines) if (m := SEC.match(ln)) and m.group(1) == "1"), 0)
    expected = [m.group(1) for ln in lines[:body_start] if (m := ARR.match(ln))]
    # the arrangement as printed, more leniently: '70.Presentment ...', '7. “Drawer”, “Drawee”.' (NI Act 1881)
    listed = {}
    for ln in lines[:body_start]:
        if (m := ARR_LIST.match(ln)) and m.group(1) not in listed:
            listed[m.group(1)] = _title_key(m.group(2))
    # sections in order
    secs, cur, last = [], None, (0, "")
    for ln in lines[body_start:]:
        if re.match(r"^\s*STATEMENT OF OBJECTS AND REASONS", ln):
            break                           # India Code prints append it after the Act (SC/ST 1989, HAMA 1956)
        if g := re.match(r"^(\s{0,12})(\d{4,5})([A-Z]{0,2}\.\s.*)$", ln):
            # footnote number glued to the section number: '1151. Care to be taken' = 1 + 151 (Contract Act 1872)
            n = next((n for n in (g.group(2)[1:], g.group(2)[2:])
                      if n[0] != "0" and key(n) > last and key(n)[0] - last[0] <= 2), None)
            if n:
                ln = g.group(1) + n + g.group(3)
        m = SEC.match(ln)
        if not m and (m2 := SEC_NO_STOP.match(ln)) and m2.group(1) in listed:
            # 'N. Title—text' without the full stop: only when the title is the listed one
            t1, t2 = _title_key(m2.group(2)), listed[m2.group(1)]
            if t1 and t2 and (t1.startswith(t2) or t2.startswith(t1)):
                m = m2
        if not m and (m3 := STUB.match(ln)) and (m3.group(1) in listed or key(m3.group(1))[0] == last[0] + 1):
            m = m3                          # '76.[‘Goods’ defined.] Rep. by s. 65, ibid.' (Contract Act 1872)
        num = m.group(1) if m else ""
        if m and key(num) > last and key(num)[0] - last[0] <= 5:
            last = key(num)
            # a title matched without the full stop keeps it: "“Cheque.”" -> "“Cheque”"
            title = re.sub(r"\.(?=[”\"]?$)", "", MARK.sub("", m.group(2)).strip())
            cur = {"num": num, "title": title, "body": [m.group(3) or ""]}
            secs.append(cur)
        elif cur is not None:
            if (SCHED.match(ln) or re.search(r"\d{0,2}\[THE SCHEDULE\b", ln)) and expected \
                    and key(cur["num"]) >= key(expected[-1]):
                break                       # "1[THE SCHEDULE" can sit after a table header (SC/ST 1989)
            if HEADING.fullmatch(ln.strip()) and re.search(r"[A-Z]{3,}", ln):
                continue                    # "PART V", "MISCELLANEOUS", "CHAPTER III": not section text
            cur["body"].append(ln.strip())

    with open(a.out, "w", encoding="utf-8") as f:
        f.write(f"---\nact: {a.act}\ndomain: {a.domain}\njurisdiction: {a.jurisdiction}\n"
                f"source_url: {a.source_url}\nsource_name: {a.source_name}\ndate: {a.date}\n---\n\n")
        for s in secs:
            body = re.sub(r"\n{3,}", "\n\n", "\n".join(s["body"])).strip()
            body = re.sub(r"(?<=[a-z,;])\n(?=[a-z(])", " ", body)
            f.write(f"## Section {s['num']} — {s['title']}\n{body}\n\n")

    got = {s["num"] for s in secs}
    expected = list(dict.fromkeys(expected + list(listed)))
    missing = [e for e in expected if e not in got]
    extra = [g for g in got if g not in set(expected)]
    short = [s["num"] for s in secs if len(" ".join(s["body"])) < 40]
    print(f"{a.pdf}\n  expected(arrangement)={len(expected)} parsed={len(secs)} missing={missing[:40]} extra={sorted(extra)[:20]} very_short={short[:20]}")

if __name__ == "__main__":
    sys.exit(main())
