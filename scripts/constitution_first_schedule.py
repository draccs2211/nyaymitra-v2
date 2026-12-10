"""The Constitution's First Schedule (States and Union territories), rebuilt from the print's own text.

Its pages are a two-column table (Name | Territories). The layout text interleaves the two columns and
the reading-order text lists all names of a page before their paragraphs, so neither gives entries
directly. Each entry below names its State / Union territory as printed (amendment markers kept) and
the first and last words of its territories paragraph; the paragraph is cut from the reading-order
text, and every cut is checked word by word against the layout text of the same pages (the words
must appear there in the same order), so nothing in an entry is typed by hand. The entry order and
names were checked against the page images (pages 284-293 of the 1 May 2026 pocket edition).
"""
import os
import re
import subprocess
from typing import Dict, List

# (name as printed, first words, last words, words printed inside the paragraph by the name column)
STATES = [
    ("1. Andhra Pradesh", "2[The territories specified in sub-section (1) of section 3 of the Andhra State",
     "Andhra Pradesh Reorganisation Act, 2014].", ()),
    ("2. Assam", "The territories which immediately before the commencement of this Constitution were comprised in the Province of Assam",
     "Hundredth Amendment) Act, 2015.]", ()),
    ("3. Bihar", "1[The territories which immediately before the commencement of this Constitution were either comprised in the Province of Bihar",
     "Bihar Reorganisation Act, 2000].]", ()),
    ("3[4. Gujarat", "The territories referred to in sub-section (1) of section 3 of the Bombay",
     "Bombay Reorganisation Act, 1960.]", ()),
    ("5. Kerala", "The territories specified in sub-section (1) of section 5 of the States",
     "States Reorganisation Act, 1956.", ()),
    ("6. Madhya Pradesh", "The territories specified in sub-section (1) of section 9 of the States",
     "Madhya Pradesh Reorganisation Act, 2000].", ()),
    ("1[7. Tamil Nadu]", "The territories which immediately before the commencement of this Constitution were either comprised in the Province of Madras",
     "of Boundaries) Act, 1959.]", ()),
    ("4[8. Maharashtra", "The territories specified in sub-section (1) of section 8 of the States",
     "Bombay Reorganisation Act, 1960.]", ()),
    ("5[6[9.] Karnataka]", "The territories specified in sub-section (1) of section 7 of the States",
     "(Transfer of Territory) Act, 1968.]", ()),
    ("1[10.] 2[Odisha]", "The territories which immediately before the commencement of this Constitution were either comprised in the Province of Orissa",
     "part of that Province.", ()),
    ("1[11.] Punjab", "The territories specified in section 11 of the States",
     "Punjab Reorganisation Act, 1966.]", ()),
    ("1[12.] Rajasthan", "The territories specified in section 10 of the States",
     "(Transfer of Territories) Act, 1959].", ()),
    ("1[13.] Uttar Pradesh", "2[The territories which immediately before the commencement of this Constitution were either comprised in the Province known as the United Provinces",
     "(Alteration of Boundaries) Act, 1979.]", ()),
    ("1[14.] West Bengal", "The territories which immediately before the commencement of this Constitution were either comprised in the Province of West Bengal",
     "Hundredth Amendment) Act, 2015.]", ()),
    ("1[2[* * * * *]]", None, None, ()),
    ("3[4[15.] Nagaland", "The territories specified in sub-section (1) of section 3 of the State of Nagaland",
     "State of Nagaland Act, 1962.]", ()),
    ("3[5[16.] Haryana", "6[The territories specified in sub-section (1) of section 3",
     "section 4 of that Act.]]", ()),
    ("3[7[17.] Himachal Pradesh", "The territories which immediately before the commencement of this Constitution were being administered as if they were Chief Commissioners",
     "Punjab Reorganisation Act, 1966.]", ()),
    ("3[8[18.] Manipur", "The territory which immediately before the commencement of this Constitution was being administered as if it were a Chief Commissioner’s Province under the name of Manipur",
     "under the name of Manipur.]", ()),
    ("1[19.] Tripura", "The territory which immediately before the commencement of this Constitution was being administered as if it were a Chief Commissioner’s Province under the name of Tripura",
     "(One Hundredth Amendment) Act, 2015.]", ()),
    ("1[20.] Meghalaya", "The territories specified in section 5 of the North-Eastern",
     "Hundredth Amendment) Act, 2015.]", ()),
    ("1[3[21.] Sikkim", "The territories which immediately before the commencement of the Constitution (Thirty-sixth",
     "were comprised in Sikkim.]", ()),
    ("1[4[22.] Mizoram", "The territories specified in section 6 of the North-Eastern",
     "(Reorganisation) Act, 1971.]", ()),
    ("1[5[23.] Arunachal Pradesh", "The territories specified in section 7 of the North-Eastern",
     "(Reorganisation) Act, 1971.]", ("Pradesh",)),
    ("1[6[24.] Goa", "The territories specified in section 3 of the Goa, Daman and Diu",
     "Diu Reorganisation Act, 1987.]", ()),
    ("1[2[25.] Chhattisgarh", "The territories specified in section 3 of the Madhya Pradesh Reorganisation Act, 2000.]",
     "Madhya Pradesh Reorganisation Act, 2000.]", ()),
    ("1[3[26.] 4[Uttarakhand]", "The territories specified in section 3 of the Uttar Pradesh Reorganisation Act, 2000.]",
     "Uttar Pradesh Reorganisation Act, 2000.]", ()),
    ("1[5[27.] Jharkhand", "The territories specified in section 3 of the Bihar Reorganisation Act, 2000.]",
     "Bihar Reorganisation Act, 2000.]", ()),
    ("1[6[28.] Telangana", "The territories specified in section 3 of the Andhra Pradesh Reorganisation Act, 2014.]",
     "Andhra Pradesh Reorganisation Act, 2014.]", ()),
]
UNION_TERRITORIES = [
    ("1. Delhi", "The territory which immediately before the commencement of this Constitution was comprised in the Chief Commissioner’s Province of Delhi.",
     "Province of Delhi.", ()),
    ("7[* * * * *]", None, None, ()),
    ("8[2.] The Andaman and Nicobar Islands", "The territory which immediately before the",
     "Andaman and Nicobar Islands.", ("and Nicobar", "Islands")),
    ("1[3.] 2[Lakshadweep]", "The territory specified in section 6 of the States",
     "States Reorganisation Act, 1956.", ()),
    ("3[1[4.] Dadra and Nagar Haveli and Daman and Diu", "The territory which immediately before the eleventh day of August, 1961",
     "Diu Reorganisation Act, 1987.]", ()),
    ("4[1[*]3[* * * *]", None, None, ()),
    ("5[1[6.] 6[Puducherry]", "The territories which immediately before the sixteenth day of August, 1962",
     "Mahe and Yanam.]", ()),
    ("7[1[7.] Chandigarh", "The territories specified in section 4 of the Punjab Reorganisation Act, 1966.]",
     "Punjab Reorganisation Act, 1966.]", ()),
    ("1[* * * * *]", None, None, ()),
    ("1[* * * * *]", None, None, ()),
    ("2[8. Jammu and Kashmir", "The territories specified in section 4 of the Jammu and Kashmir Reorganisation Act, 2019.",
     "Reorganisation Act, 2019.", ()),
    ("9. Ladakh", "The territories specified in section 3 of the Jammu and Kashmir Reorganisation Act, 2019.]",
     "Reorganisation Act, 2019.]", ()),
]


def _pdftotext(pdf: str, first: int, last: int, layout: bool) -> str:
    exe = os.environ.get("PDFTOTEXT", "pdftotext")
    args = [exe, "-f", str(first), "-l", str(last)] + (["-layout"] if layout else []) + ["-enc", "UTF-8", pdf, "-"]
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          check=True).stdout


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("—", "--")).strip()


def _words(text: str) -> List[str]:
    # line-end hyphens ('sub-' / 'section') are split differently by the two modes: compare without them
    return re.sub(r"-\s+", "-", text).replace("-", " ").split()


def build(pdf: str, first: int, last: int, page_notes: Dict[int, List[str]]) -> str:
    """Body of '## First Schedule' from pages first..last (1-based) of the pocket edition. No entry
    runs over a page, so each page's entries are followed by that page's footnotes (`page_notes`,
    numbered from 1 on every page)."""
    pages = []
    for n in range(first, last + 1):
        # reading order drops the hyphen of a word split at a line end ('subsection'); the print
        # always writes 'sub-section'
        flow = _norm(_pdftotext(pdf, n, n, layout=False)).replace("subsection", "sub-section")
        pages.append((n, flow, _words(_norm(_pdftotext(pdf, n, n, layout=True)))))
    out = ["[Articles 1 and 4]", "", "I. THE STATES", "Name \u2014 Territories", ""]
    cur, pos = 0, 0

    def close_page():
        notes = page_notes.get(pages[cur][0], [])
        if notes:
            out.extend(["Footnotes: " + " ".join(notes), ""])

    def advance_to(name, start):
        nonlocal cur, pos
        while pages[cur][1].find(start, pos) < 0:
            close_page()
            cur, pos = cur + 1, 0
            assert cur < len(pages), f"First Schedule: start of {name!r} not found"

    def entry(name, start, end, drop, following=None):
        nonlocal cur, pos
        if start is None:
            # an omitted entry ('* * *') sits on the page of the next entry printed after it
            if following:
                advance_to(name, following)
            return name
        advance_to(name, start)
        flow, layout_words = pages[cur][1], pages[cur][2]
        s = flow.find(start, pos)
        e = flow.find(end, s)
        assert e >= 0, f"First Schedule: end of {name!r} not found"
        pos = e + len(end)
        text = flow[s:pos]
        for w in drop:                       # name-column words printed inside the paragraph
            text = text.replace(f" {w} ", " ", 1)
        # the cut must read, word by word and in order, in the layout text of its page too
        it = iter(layout_words)
        missing = [w for w in _words(text) if not any(w == x for x in it)]
        assert not missing, f"First Schedule: {name!r} words not in the layout text: {missing[:5]}"
        return f"{name} \u2014 {text}"

    def run(specs):
        for i, spec in enumerate(specs):
            following = next((x[1] for x in specs[i + 1:] if x[1]), None)
            out.extend([entry(*spec, following=following), ""])

    run(STATES)
    out += ["II. THE UNION TERRITORIES", "Name \u2014 Extent", ""]
    run(UNION_TERRITORIES)
    while cur < len(pages):
        close_page()
        cur += 1
    return "\n".join(out).strip()
