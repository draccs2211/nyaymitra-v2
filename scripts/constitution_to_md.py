"""Constitution of India (Legislative Department pocket edition, text layer) -> corpus markdown.

    python -m scripts.constitution_to_md <constitution.pdf> data/legal_corpus/constitution_of_india.md

The print (English text "as on 1st May, 2026", amendments up to the 106th Amendment Act 2023) writes
articles as '21. Title.--text', omitted ones as '390. [Title].--Omitted by ...', and puts each page's
amendment footnotes ('1. Ins. by the Constitution (...) Act, ..., s. 2 (w.e.f. ...).') at the page
bottom. Here the footnotes leave the running text and follow the article whose text on that page
carries their marker ('1[', '2*'), as 'Footnotes (p. N): ...'. The contents list gives the expected
article numbers; a heading is taken only when its number is one of the next ones expected.
Output: '## Preamble', '## Article N — Title' and '## First Schedule — ...' .. '## Twelfth Schedule'.
Appendices (100th Amendment Act text, the 2019 J&K orders) are left out, except Appendix III, quoted
under art. 370. The First Schedule's table is rebuilt by scripts/constitution_first_schedule.py.
"""
import argparse, os, re, subprocess, sys

from scripts import constitution_first_schedule

ORDINALS = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth",
            "Tenth", "Eleventh", "Twelfth"]
# titles as the contents list prints them
SCHEDULE_TITLES = {
    "First": "I. The States; II. The Union territories",
    "Second": "Part A President and Governors; Part C Speaker, Deputy Speaker, Chairman and Deputy "
              "Chairman; Part D Judges of the Supreme Court and of the High Courts; Part E "
              "Comptroller and Auditor-General of India",
    "Third": "Forms of Oaths or Affirmations",
    "Fourth": "Allocation of seats in the Council of States",
    "Fifth": "Provisions as to the Administration and Control of Scheduled Areas and Scheduled Tribes",
    "Sixth": "Provisions as to the Administration of Tribal Areas in the States of Assam, Meghalaya, "
             "Tripura and Mizoram",
    "Seventh": "List I Union List; List II State List; List III Concurrent List",
    "Eighth": "Languages",
    "Ninth": "Validation of certain Acts and Regulations",
    "Tenth": "Provisions as to disqualification on ground of defection",
    "Eleventh": "Powers, authority and responsibilities of Panchayats",
    "Twelfth": "Powers, authority and responsibilities of Municipalities, etc.",
}
# status notes ('> ' lines, repeated in every chunk by the loader), each backed by the print itself:
# the footnote of arts. 124A-124C says the Ninety-ninth Amendment "has been struck down by the Supreme
# Court" (judgment dated 16-10-2015); art. 370 gets Appendix III (C.O. 273) of the print
STRUCK_DOWN = ("> This print's footnote: inserted by the Constitution (Ninety-ninth Amendment) Act, 2014 "
               "(w.e.f. 13-4-2015); that amendment has been struck down by the Supreme Court (judgment "
               "dated 16-10-2015).")
NOTES = {"124A": STRUCK_DOWN, "124B": STRUCK_DOWN, "124C": STRUCK_DOWN,
         "370": "> Appendix III of this print: by C.O. 273 (declaration under article 370(3)), from 6 August "
                "2019 all clauses of article 370 cease to be operative except the clause quoted at the end "
                "of this article."}
# running page heads ('144  THE CONSTITUTION OF INDIA' + '(Part X.--The Scheduled and Tribal Areas)')
PAGE_HEAD = re.compile(r"^\s*\d*\s*THE CONSTITUTION OF INDIA\s*\d*\s*$|"
                       r"^\s*\((?:Part [IVXL]+[A-Z]?\.?--.*|[A-Z][a-z]+ Schedule)\)\s*$")
NUM = r"\d{1,3}[A-Z]{0,3}"
HEAD = re.compile(rf"^\s{{0,16}}(?:\d{{1,2}}\*?\s?\[)*\[?(\d{{0,2}}{NUM})\.\s*(.*)$")
CONTENTS_NUM = re.compile(rf"^\s*\[?({NUM})\.(?:\s|$)")
FOOT_START = re.compile(r"^\s{0,3}(\d{1,2})(?:\.\s*|\s+)(?=[A-Z\"\u201c*])")
FOOT_WORDS = re.compile(r"Amendment|w\.e\.f|w\.r\.e\.f|ibid|\bIns\.|\bSubs\.|Omitted|omitted|\bRep\.|Added|"
                        r"Renumbered|C\.O\.|\bAct,? \d{4}|\bs\. \d")
# the Second Schedule's heading is not in the text layer: its first line, the articles it serves, opens it
SCHED_FIRST_LINE = {"Second": re.compile(r"^\[Articles 59\(3\), 65\(3\)")}
SCHED_HEAD = re.compile(r"(?:^|\s|\[)(" + "|".join(o.upper() for o in ORDINALS) + r") SCHEDULE\s*$")


def pdf_pages(pdf):
    exe = os.environ.get("PDFTOTEXT", "pdftotext")
    raw = subprocess.run([exe, "-layout", "-enc", "UTF-8", pdf, "-"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", check=True).stdout
    # the heading dash is an em dash with -enc UTF-8; '--' internally, an em dash again on output
    # art. 124C prints its dash as two undecodable bytes
    # arts. 124A-124C print it as two en dashes; private-use glyphs (U+F02A before art. 370) are dropped
    raw = re.sub(r"[\ue000-\uf8ff]", "", raw.replace("\u2013\u2013", "--"))
    return [p.replace("\u2014", "--").replace("\ufffd\ufffd", "--").split("\n") for p in raw.split("\f")]


def head(ln, expected):
    """(article number, rest of line) when `ln` starts with a listed article number. A footnote
    marker glued to the number ('731D.' = 7 + 31D, '4268A.') is dropped; '330A. Title.-' at the line
    end counts as the heading dash."""
    m = HEAD.match(ln)
    if not m:
        return None
    raw = m.group(1)
    num = next((raw[k:] for k in (0, 1, 2) if raw[k:] in expected and raw[k:k + 1] != "0"), None)
    if num is None:
        return None
    rest = re.sub(r"\.-\s*$", ".--", m.group(2))
    return num, rest


def split_footnotes(lines):
    """(text lines, [(number, footnote text)]) of one page. The footnote block runs from a line
    '1. Ins. by ...' (or '* Article 239A has been ...') to the page end; footnote numbers restart at
    1 on every page (a page can open with note 2 or 3 when its note 1 was not printed), so a later line opens a new note only when it carries the next number."""
    for i, ln in enumerate(lines):
        m = FOOT_START.match(ln)
        star = re.match(r"^\*\s*[A-Z]", ln)
        if not ((m and int(m.group(1)) <= 3) or star):
            continue
        probe = [l.strip() for l in lines[i:] if l.strip()][:3]
        if not FOOT_WORDS.search(" ".join(probe)):
            continue
        notes, cur, nxt = [], None, int(m.group(1)) if m else 1
        for f in lines[i:]:
            if not f.strip():
                continue
            fm = FOOT_START.match(f)
            if fm and int(fm.group(1)) == nxt:
                cur = [fm.group(1), f.strip()]
                notes.append(cur)
                nxt += 1
            elif cur is None:
                cur = ["*", f.strip()]
                notes.append(cur)
            else:
                cur[1] += " " + f.strip()
        return lines[:i], [(n, re.sub(r"\s+", " ", t)) for n, t in notes]
    return lines, []


def is_heading_line(ln):
    """Centred Part / Chapter / sub-heading lines ('PART III', 'Right to Freedom')."""
    s = ln.strip()
    indent = len(ln) - len(ln.lstrip())
    if re.match(r"^(?:\d{1,2}\[)?(?:PART|CHAPTER) [IVXL]+[A-Z]?\b", s):
        return True                             # 'CHAPTER VI.--SUBORDINATE COURTS' at the margin
    return indent >= 20 and len(s) < 75 and not re.search(r"[.;:,]$|--$", s)


def tidy(body_lines):
    text = "\n".join(l.strip() for l in body_lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    text = re.sub(r"(?<=[a-z,;\-])\n(?=[a-z(])", " ", text)       # wrapped sentence lines
    return text.replace("--", "—")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("out")
    a = ap.parse_args()
    pages = pdf_pages(a.pdf)

    # body starts at the second 'THE CONSTITUTION OF INDIA' followed by 'PREAMBLE' (the first is the contents)
    starts = [(p, i) for p, lines in enumerate(pages) for i, ln in enumerate(lines)
              if ln.strip() == "PREAMBLE"]
    (cp, ci), (bp, bi) = starts[0], starts[1]
    contents = [ln for p in range(cp, bp + 1) for ln in pages[p]][ci:]
    expected = []
    for ln in contents:
        if re.match(r"^\s*SCHEDULES\s*$", ln):
            break
        if (m := CONTENTS_NUM.match(ln)) and m.group(1) not in expected:
            expected.append(m.group(1))

    listed = set(expected)
    preamble, secs, cur = [], [], None
    pos = 0                       # index into expected of the next article
    footnotes_out = {}            # id(section) -> list of footnote strings
    page_notes = {}               # PDF page number -> its footnotes
    sched_page = {}               # Schedule name -> index of the page it starts on
    in_schedules, sched_i = False, 0
    for p in range(bp, len(pages)):
        lines = pages[p][bi + 1:] if p == bp else pages[p]
        text, notes = split_footnotes(lines)
        page_notes[p + 1] = [t for _, t in notes]
        on_page = []              # (section, text on this page)
        if cur is not None:
            on_page.append((cur, []))
        stop = False
        merged, i = [], 0
        # join an article heading whose title wraps before '.--'
        while i < len(text):
            ln = text[i]
            h = None if in_schedules else head(ln, listed)
            if h and "--" not in h[1]:
                j, joined = i + 1, ln.rstrip()
                while j < len(text) and j - i <= 4 and "--" not in joined:
                    if text[j].strip():
                        joined += " " + text[j].strip()
                    j += 1
                if "--" in re.sub(r"\.-\s*$", ".--", joined):
                    merged.append(joined)
                    i = j
                    continue
            merged.append(ln)
            i += 1
        for ln in merged:
            s = ln.strip()
            if PAGE_HEAD.match(ln):
                continue
            if re.match(r"^APPENDIX I\b", s):
                stop = True
                break
            sm = SCHED_HEAD.search(ln)
            first = sched_i < 12 and SCHED_FIRST_LINE.get(ORDINALS[sched_i], re.compile("^$")).match(s)
            if sched_i < 12 and ((sm and sm.group(1).title() == ORDINALS[sched_i]) or (first and s)):
                in_schedules = True
                sched_page[ORDINALS[sched_i]] = p
                name = ORDINALS[sched_i]
                sched_i += 1
                cur = {"label": f"{name} Schedule", "title": SCHEDULE_TITLES[name], "body": [s] if first else []}
                secs.append(cur)
                on_page.append((cur, []))
                continue
            h = None if in_schedules else head(ln, listed)
            if h and h[0] in expected[pos:pos + 4] and "--" in h[1]:
                num = h[0]
                pos = expected.index(num, pos) + 1
                title, _, rest = h[1].partition("--")
                title = re.sub(r"\d{1,2}\s?\[|[\[\]]", "", title).strip().rstrip(".").strip()
                cur = {"label": f"Article {num}", "title": title, "body": [rest]}
                secs.append(cur)
                on_page.append((cur, [ln]))     # the whole line: its marker ('2[226.') is the article's
                continue
            if cur is None:
                if s and not is_heading_line(ln):
                    preamble.append(ln)
                continue
            if not in_schedules and is_heading_line(ln):
                continue
            cur["body"].append(ln)
            on_page[-1][1].append(ln)
        # page footnotes -> the article on this page whose text carries the marker, else the last one
        target_default = on_page[-1][0] if on_page else None
        for n, t in notes:
            target = next((sec for sec, ls in on_page
                           if re.search(rf"(?<!\d){n}\s?[\[*]", " ".join(ls))), target_default)
            if target is not None:
                footnotes_out.setdefault(id(target), []).append(f"{t}")
            elif preamble:
                preamble.append(f"@@FOOT {t}")
        if stop:
            break

    # First Schedule: a two-column table, rebuilt entry by entry from the print's text
    first = next(x for x in secs if x["label"] == "First Schedule")
    first["body"] = constitution_first_schedule.build(a.pdf, sched_page["First"] + 1, sched_page["Second"],
                                                      page_notes).split("\n")
    footnotes_out.pop(id(first), None)

    # Appendix III: the declaration under art. 370(3), quoted at the end of art. 370
    rest_text = "\n".join("\n".join(pg) for pg in pages[p:])
    decl = re.search(r"C\.O\. 273\s*(.*?)\n\s*1\.\s*Published with the Ministry of Law and Justice,"
                     r"\s*\(Legislative Department\) notification\s*No\. (G\.S\.R\. 562\(E\)), dated the 6th August,"
                     r"\s*2019", rest_text, re.DOTALL)
    art370 = next(x for x in secs if x["label"] == "Article 370")
    art370["body"] += ["", "Declaration under article 370(3) (Appendix III of this print; C.O. 273, published "
                       f"by notification No. {decl.group(2)}, dated 6 August 2019):"] + decl.group(1).split("\n")
    for x in secs:
        num = x["label"][8:]
        if num in NOTES:
            # the one footnote 'Ins. by ... Ninety-ninth Amendment ... struck down' covers 124A-124C
            assert num != "124A" or "struck down" in " ".join(footnotes_out.get(id(x), [])), num
            x["note"] = NOTES[num]

    with open(a.out, "w", encoding="utf-8") as f:
        f.write("---\nact: The Constitution of India\ndomain: constitutional\njurisdiction: IN\n"
                "source_url: https://legislative.gov.in/\n"
                "source_name: Legislative Department, Ministry of Law and Justice (pocket edition, "
                "text as on 1 May 2026, up to the Constitution (One Hundred and Sixth Amendment) Act, 2023)\n"
                "date: 1950-01-26\n---\n\n")
        pre_text = [l for l in preamble if not l.startswith("@@FOOT")]
        pre_notes = [l[7:] for l in preamble if l.startswith("@@FOOT")]
        f.write("## Preamble\n" + tidy(pre_text) + "\n")
        if pre_notes:
            f.write("\nFootnotes: " + " ".join(pre_notes) + "\n")
        f.write("\n")
        for s in secs:
            body = tidy(s["body"]) or "(no text)"
            note = s.get("note", "")
            f.write(f"## {s['label']} — {s['title']}\n" + (f"{note}\n" if note else "") + f"{body}\n")
            if notes := footnotes_out.get(id(s)):
                f.write("\nFootnotes: " + " ".join(notes) + "\n")
            f.write("\n")

    got = [s["label"][8:] for s in secs if s["label"].startswith("Article ")]
    missing = [e for e in expected if e not in got]
    extra = [g for g in got if g not in expected]
    short = [s["label"] for s in secs if len(" ".join(s["body"]).strip()) < 25]
    print(f"expected={len(expected)} articles={len(got)} schedules={sched_i} missing={missing[:40]} "
          f"extra={extra[:20]} very_short={short[:20]}")


if __name__ == "__main__":
    sys.exit(main())
