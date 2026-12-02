"""Append a three-column Schedule of Articles (Limitation Act, 1963) to an Act's .md.

The Schedule is a table: Description | Period of limitation | Time from which period begins
to run. pdftotext -layout keeps the columns; each page repeats the column header, which gives
the column start positions. Articles are read strictly in order 1, 2, 3, ... so page footnotes
("1. Subs. by Act ...") cannot pose as articles, and a miss shows up as a count mismatch.

Usage:
  python scripts/schedule_articles_to_md.py <pdf> <act.md> --expected 137
Writes "## Article N — <description>" blocks after the sections (the loader stores them with
section "Article N"). PDFTOTEXT env var can point at poppler's pdftotext.
"""
import argparse, os, re, subprocess, sys

HEADER = re.compile(r"Description of (suit|appeal|application)")
DIVISION = re.compile(r"^\s*(FIRST|SECOND|THIRD) DIVISION\s*[—–-]\s*([A-Z ]+)$")
PART = re.compile(r"^\s*PART\s+([IVXLC]+)\.?\s*[—–-]\s*(.+)$")
FOOTNOTE = re.compile(r"^\d{1,2}\.\s+(Subs\.|Ins\.|Omitted|Rep\.|Added|Certain words)|w\.e\.f\.")
# the column header sometimes wraps ("Period of" / "limitation") onto a second line
HEADER_WORDS = {"description", "of", "suit", "appeal", "application", "period", "limitation", "time",
                "from", "which", "begins", "to", "run"}
ARTICLE = re.compile(r"^(\d{1,3})\.\s*(.*)$")
# "Three years.", "Ninety days.", "[Sixty days]." (amended), "Thirty years."
PERIOD = re.compile(r"\[?[A-Z][a-z]+(?:[- ][a-z]+)?\s(?:years?|months?|days?)\]?\.")


def columns(line, cols):
    """Split one table row into (description, period, time).

    Column positions drift from row to row, so a row that states a period ("Three years.") is
    split around that phrase and its positions are remembered in `cols` (per article) for the
    continuation rows that follow."""
    m = PERIOD.search(line)
    if m and m.start() > 15:
        rest = line[m.end():]
        t = len(line) - len(rest.lstrip()) if rest.strip() else cols.get("t", m.end() + 2)
        cols.update(p=m.start(), t=t)
        return [line[:m.start()].strip(), m.group().strip(), rest.strip()]
    p, t = cols.get("p", 10 ** 6), cols.get("t", 10 ** 6)
    out = ["", "", ""]
    for seg in re.finditer(r"\S+(?: \S+)*", line):
        col = 0 if seg.start() < p - 3 else (1 if seg.start() < t - 3 else 2)
        out[col] = (out[col] + " " + seg.group()).strip()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("md")
    ap.add_argument("--expected", type=int, default=0)
    ap.add_argument("--pdftotext", default=os.environ.get("PDFTOTEXT", "pdftotext"))
    a = ap.parse_args()

    raw = subprocess.run([a.pdftotext, "-layout", "-enc", "UTF-8", a.pdf, "-"], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", check=True).stdout
    lines = raw.splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == "THE SCHEDULE")

    arts, cur, n = [], None, 1
    started = False
    division = part = ""
    for line in lines[start:]:
        s = line.strip()
        if not s or re.fullmatch(r"\d{1,3}", s):
            continue
        if HEADER.search(line):
            started = True
            continue
        if (m := DIVISION.match(line)):
            division = f"{m.group(1).title()} Division — {m.group(2).strip().title()}"
            part = ""
            continue
        if (m := PART.match(line)) and line.startswith(" "):
            part = f"Part {m.group(1)} — {m.group(2).strip().rstrip('.').capitalize()}"
            continue
        if FOOTNOTE.search(s) or set(re.findall(r"[a-z]+", s.lower())) <= HEADER_WORDS:
            continue
        if not started:
            continue
        m = ARTICLE.match(line) if not line.startswith("  ") else None
        if m and int(m.group(1)) == n:
            cols = {}
            desc, period, time = columns(line, cols)
            cur = {"num": n, "desc": [ARTICLE.match(desc).group(2) if ARTICLE.match(desc) else desc],
                   "period": [period], "time": [time], "division": division, "part": part, "cols": cols}
            arts.append(cur); n += 1
            continue
        if cur is not None:
            desc, period, time = columns(line, cur["cols"])
            cur["desc"].append(desc); cur["period"].append(period); cur["time"].append(time)

    join = lambda xs: re.sub(r"\s+", " ", " ".join(x for x in xs if x)).strip()
    with open(a.md, "a", encoding="utf-8", newline="\n") as f:
        for art in arts:
            desc, period, time = join(art["desc"]), join(art["period"]), join(art["time"])
            where = "; ".join(x for x in (art["division"], art["part"]) if x)
            f.write(f"## Article {art['num']} — {desc.rstrip('.')}\n"
                    f"The Schedule (Periods of limitation), {where}.\n"
                    f"Description: {desc}\nPeriod of limitation: {period}\n"
                    f"Time from which period begins to run: {time}\n\n")
    short = [x["num"] for x in arts if not join(x["period"]) or not join(x["time"])]
    ok = "OK" if not a.expected or len(arts) == a.expected else f"MISMATCH (expected {a.expected})"
    print(f"{os.path.basename(a.pdf)}: articles={len(arts)} {ok} missing_period_or_time={short}")


if __name__ == "__main__":
    sys.exit(main())
