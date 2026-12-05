"""Convert the India Code PDF of the Code of Civil Procedure, 1908 into the corpus .md format:
sections 1-158 as "## Section N — Title", then the First Schedule as "## Order XXXIX Rule 1 — Title".

The First Schedule is harder than an Act's body: rule numbers restart in every Order, page
footnotes ("1. Subs. by Act 104 of 1976 ...") look like rules, and STATE AMENDMENT blocks quote
whole Orders and rules ("ORDER IV-A", UP). So a rule heading is taken only when it is the next
rule the arrangement (table of contents) lists for the current Order and its title matches;
everything else, state amendments included, stays in the text of the rule it follows.
Orders added for commercial disputes (Commercial Courts Act, 2015: Order XI substituted,
Orders XIII-A and XV-A inserted; marked "*[ORDER ..." and not in the arrangement) are kept as
"Order XI (commercial disputes)" etc., with rules taken in increasing order.
The Appendices (forms) are left out.

Usage: python -m scripts.cpc_to_md <pdf> <out.md> --source-url URL [--source-name ...]
Prints sections and rules parsed vs listed in the arrangement.
"""
import argparse
import difflib
import re
import sys

from scripts.pdf_to_md import ARR, HEADING, MARK, SEC, key, read_lines

FIRST_SCHEDULE = re.compile(r"^\s*THE FIRST SCHEDULE\s*$")
APPENDIX_A = re.compile(r"^\s*APPENDIX\s+A\s*$")
# "ORDER XXXIX", "1[ORDER XVI A" (footnote number on the line above), "*[ORDER XIII-A", "[ORDER XXVII A]",
# '"ORDER IV-A' (quoted inside a state amendment)
ORDER = re.compile(r"^\s*(\*)?\s*\[?\s*([“\"])?ORDER\s+([IVXL]+)\s*-?\s*(A)?\]?\s*$")
STATE = re.compile(r"^\s*STATE AMENDMENTS?\s*$")
ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50}


def roman(s):
    n = 0
    for i, ch in enumerate(s):
        v = ROMAN[ch]
        n += -v if i + 1 < len(s) and ROMAN[s[i + 1]] > v else v
    return n


def order_label(numeral, suffix):
    return numeral + ("-A" if suffix else "")


def similar(a, b):
    """Title match; the arrangement may shorten a title ("Form of appeal" for
    "Form of appeal. What to accompany memorandum")."""
    a, b = (re.sub(r"[^a-z0-9 ]", "", x.lower()).strip() for x in (a, b))
    if a and b and (a.startswith(b) or b.startswith(a)):
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


# a heading whose period is missing before the dash ("judgment-debtor—Where ..."): used only
# when the title matches the arrangement
SEC_NO_STOP = re.compile(r"^\s{0,12}(?:\d{0,2}\[)?(\d{1,3}[A-Z]{0,2})\.\s+(.{3,250}?)\]?[—–]\s*(.*)$")


def tidy(ln):
    """'[ 5. How ...' -> '[5. How ...'; '[1A.When ...' -> '[1A. When ...';
    '46B . Order ...' -> '46B. Order ...'; '46-I. Application ...' -> '46I. Application ...'."""
    ln = re.sub(r"^(\s*)\[\s+(?=\d)", r"\1[", ln)
    ln = re.sub(r"^(\s*\[?\d{1,3}[A-Z]{0,2})\s+\.", r"\1.", ln)
    ln = re.sub(r"^(\s*\[?\d{1,3})-([A-Z]{1,2})\.", r"\1\2.", ln)
    return re.sub(r"^(\s*\[?\d{1,3}[A-Z]{0,2})\.(?=[A-Z])", r"\1. ", ln)


def candidates(num):
    """A footnote number printed against the heading: '860.' is footnote 8 + section 60."""
    out = [num]
    if re.fullmatch(r"\d{2,3}[A-Z]{0,2}", num):
        out += [num[1:], num[2:]] if len(num) > 2 else [num[1:]]
    return [n for n in out if n and n[0] != "0"]


def heading(ln, expected):
    """(number, title, rest) when `ln` starts the expected provision, else None.
    expected: list of (number, title) still to come, in order."""
    ln = tidy(ln)
    for rx in (SEC, SEC_NO_STOP):
        m = rx.match(ln)
        if not m:
            continue
        title = MARK.sub("", m.group(2)).strip()
        for k, (exp_num, exp_title) in enumerate(expected[:8]):   # repealed ones (ss.68-72) never match
            if exp_num in candidates(m.group(1)) and similar(title, exp_title) >= (0.6 if rx is SEC else 0.8):
                return k, exp_num, title, m.group(3)
    return None


def arrangement_rules(lines):
    """{order label: [(rule, title), ...]} from the table of contents of the First Schedule."""
    out, cur = {}, None
    for ln in lines:
        m = ORDER.match(ln)
        if m:
            cur = order_label(m.group(3), m.group(4))
            out[cur] = []
        elif cur and (a := ARR.match(tidy(ln))):
            out[cur].append((a.group(1), MARK.sub("", a.group(2)).strip().rstrip(".")))
    return out


def parse_sections(lines, expected):
    secs, cur, todo = [], None, list(expected)
    for ln in lines:
        h = heading(ln, todo)
        if h:
            k, num, title, rest = h
            todo = todo[k + 1:]
            cur = {"num": num, "title": title, "body": [rest]}
            secs.append(cur)
        elif cur is not None:
            if HEADING.fullmatch(ln.strip()) and re.search(r"[A-Z]{3,}", ln):
                continue                    # "PART V", "MISCELLANEOUS": not section text
            cur["body"].append(ln.strip())
    return secs


def parse_orders(lines, expected):
    rules, cur, order, todo, seen, last, in_state = [], None, None, [], set(), (0, ""), False
    for ln in lines:
        om = ORDER.match(ln)
        if om and not om.group(2) and not (in_state and om.group(1) is None and order_label(om.group(3), om.group(4)) not in expected):
            label = order_label(om.group(3), om.group(4))
            commercial = label in seen or (om.group(1) == "*" and label not in expected)
            order = label + (" (commercial disputes)" if commercial else "")
            seen.add(label)
            todo = [] if commercial else list(expected.get(label, []))
            last, in_state = (0, ""), False
            continue
        if STATE.match(ln):
            in_state = True
        accepted = None
        if order and not ln.lstrip().startswith(("“", '"')):
            if todo:
                h = heading(ln, todo)
                if h:
                    todo = todo[h[0] + 1:]
                    accepted = h[1:]
            elif " (commercial" in order and not in_state and (m := SEC.match(tidy(ln))):
                if key(m.group(1)) > last and key(m.group(1))[0] - last[0] <= 3:
                    accepted = (m.group(1), MARK.sub("", m.group(2)).strip(), m.group(3))
        if accepted:
            num, title, rest = accepted
            last, in_state = key(num), False
            cur = {"order": order, "num": num, "title": title, "body": [rest]}
            rules.append(cur)
        elif cur is not None:
            s = ln.strip()
            if not in_state and s and len(ln) - len(ln.lstrip()) >= 25 and len(s) < 90 and not s.endswith((".", ";", ":", ",")):
                continue                    # centred sub-headings: "Temporary injunctions"
            if HEADING.fullmatch(s) and re.search(r"[A-Z]{3,}", s) and not in_state:
                continue
            cur["body"].append(s)
    return rules


def text(body):
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(body)).strip()
    return re.sub(r"(?<=[a-z,;])\n(?=[a-z(])", " ", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("out")
    ap.add_argument("--source-url", required=True)
    ap.add_argument("--source-name", default="India Code (official text)")
    ap.add_argument("--date", default="1908-03-21")
    a = ap.parse_args()
    lines = read_lines(a.pdf)

    fs = [i for i, ln in enumerate(lines) if FIRST_SCHEDULE.match(ln)]
    if len(fs) < 2:
        sys.exit("expected THE FIRST SCHEDULE twice (arrangement and body)")
    arr_fs, body_fs = fs[0], fs[1]
    appendix = next(i for i in range(body_fs, len(lines)) if APPENDIX_A.match(lines[i]))
    body_start = next(i for i in range(arr_fs, body_fs) if (m := SEC.match(lines[i])) and m.group(1) == "1")

    # the arrangement follows the list of amending Acts (numbered too)
    arr_start = next(i for i, ln in enumerate(lines) if re.match(r"^\s*ARRANGEMENT OF SECTIONS\s*$", ln))
    expected_secs = []
    for ln in lines[arr_start:arr_fs]:
        if (m := ARR.match(ln)) and m.group(1) not in {n for n, _ in expected_secs}:
            expected_secs.append((m.group(1), MARK.sub("", m.group(2)).strip().rstrip(".")))
    expected_rules = arrangement_rules(lines[arr_fs:body_start])
    secs = parse_sections(lines[body_start:body_fs], expected_secs)
    rules = parse_orders(lines[body_fs:appendix], expected_rules)

    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"---\nact: The Code of Civil Procedure, 1908\ndomain: civil\njurisdiction: IN\n"
                f"source_url: {a.source_url}\nsource_name: {a.source_name}\ndate: {a.date}\n---\n\n")
        for s in secs:
            f.write(f"## Section {s['num']} — {s['title']}\n{text(s['body'])}\n\n")
        for r in rules:
            f.write(f"## Order {r['order']} Rule {r['num']} — {r['title']}\n{text(r['body'])}\n\n")

    got = {s["num"] for s in secs}
    print(f"sections: listed={len(expected_secs)} parsed={len(secs)} "
          f"missing={[(n, t) for n, t in expected_secs if n not in got]}")
    total = sum(len(v) for v in expected_rules.values())
    parsed = {(r["order"], r["num"]) for r in rules}
    missing = [f"{o} r.{n}" for o, lst in expected_rules.items() for n, _ in lst if (o, n) not in parsed]
    commercial = sorted({r["order"] for r in rules if "commercial" in r["order"]})
    print(f"rules: listed={total} parsed={len(rules)} missing={missing[:40]} commercial={commercial}")
    short = [f"{r['order']} r.{r['num']}" for r in rules if len(" ".join(r["body"])) < 30]
    print(f"very short: {short[:20]}")


if __name__ == "__main__":
    main()
