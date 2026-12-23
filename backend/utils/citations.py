"""
Citation guard shared by analysis and drafting (CLAUDE.md: never invent citations).

Two deterministic checks against the retrieved legal context:
- provision numbers (Section / s. / धारा / Article / अनुच्छेद N) that never appear
  in the context. Numbers only, not which Act they belong to: catches invented
  provisions, not a real number attributed to the wrong Act. CPC citations
  ("Order XXXIX Rule 1", "O. 39 r. 1") are checked as (order, rule) pairs.
  A number glued to an Act's short form ("BNS 483", "CrPC s. 438") is checked
  against that Act: flagged when the short form is a source Act's initials
  and that Act's sources lack the number, or when it is no source Act's
  initials but the number belongs to another source Act (BNSS 483 written
  as "BNS 483").
- Act names ("Shops and Establishments Act, 1953", "RTI Act, 2005", "उपभोक्ता
  संरक्षण अधिनियम, 2019") that match no Act in the context. English names must
  share the year (when given) and most of their words, or be its abbreviation;
  Hindi names (अधिनियम / संहिता / एक्ट) can't be compared word for word with
  English titles, so only their year is checked; a Hindi name without a year
  is flagged only when the sources name no Act at all.
This is string matching against sources, not classification: it flags, it
never decides what the law is.
"""
import re
from typing import Iterable, List, NamedTuple, Optional, Set

# "s." counts only as a standalone abbreviation ("s.70", "s. 2(zh)"), never the end of a
# word, and the number must follow on the same line: "circumstances.\n3. File ..." is a
# numbered list, not "s. 3" (false alarm seen in the 2026-11-30 E2E run).
_CITE_RE = re.compile(
    r"(?:\bsection|\bsec\.|(?<![A-Za-z])s\.|धारा|\barticle|अनुच्छेद)[ \t]*(\d+[A-Z]?)(?:\(\d+\))?",
    re.IGNORECASE,
)

# ── provision numbers ──────────────────────────────────────────────────────────

def cited_numbers(text: str) -> Set[str]:
    return {m.upper() for m in _CITE_RE.findall(text or "")}


def find_unverified_citations(texts: Iterable[str], allowed_context: str) -> List[str]:
    """Provision numbers (and CPC Order/Rule pairs) cited in `texts` that never appear in `allowed_context`."""
    texts = list(texts)
    allowed = cited_numbers(allowed_context)
    cited: Set[str] = set()
    for t in texts:
        cited |= cited_numbers(t)
    return (sorted(cited - allowed) + find_unverified_order_rules(texts, allowed_context)
            + find_unverified_short_forms(texts, allowed_context))


# ── "BNS 483": a number glued to an Act's short form ───────────────────────────
# Short form = 2-10 letters with at least two capitals ("BNS", "B.N.S.S.", "CrPC", "SC/ST"), then
# the number (at most 3 digits, so "BNS 2023" is a year, not a section).
_SHORT_CITE_RE = re.compile(
    r"(?<![\w./&])((?=[A-Za-z./&]*[A-Z][A-Za-z./&]*[A-Z])[A-Za-z][A-Za-z./&]{1,9})"
    r"[ \t]+(?:(?i:section|sec\.|s\.)[ \t]*)?(\d{1,3}[A-Z]?)(?![\d\w])(?!/\d)")   # "FIR 245/2025" is a case number
_SOURCE_LINE_RE = re.compile(r"^Source: (.+?)\.$", re.MULTILINE)


def _short_letters(form: str) -> str:
    return re.sub(r"[^a-z]", "", form.lower())


# Short forms in use that are not the title's initials: the Codes are named as "Criminal/Civil Procedure Code"
_CONVENTIONAL_SHORT_FORMS = {"code of criminal procedure": {"crpc"}, "code of civil procedure": {"cpc"}}


def _act_short_forms(act: str) -> Set[str]:
    """"The Bharatiya Nyaya Sanhita, 2023" -> {"bns"}; "The Indian Penal Code, 1860" -> {"ip", "ipc"};
    "The Code of Criminal Procedure, 1973" also "crpc" (a review found "CrPC 438" flagged with s.438 in its source)."""
    with_code = [w for w in _words(act) if not w.isdigit() and w not in {"act", "the"}]
    name = " ".join(w for w in _words(act) if not w.isdigit() and w != "the")
    conventional = {f for title, forms in _CONVENTIONAL_SHORT_FORMS.items() if name.startswith(title) for f in forms}
    return _initials(act) | {"".join(w[0] for w in with_code)} | conventional - {""}


def _numbers_by_act(allowed_context: str) -> dict:
    """Section numbers in the context, per source Act (the text after each "Source: <Act>." line)."""
    out: dict = {}
    marks = list(_SOURCE_LINE_RE.finditer(allowed_context or ""))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(allowed_context)
        out.setdefault(m.group(1), set()).update(cited_numbers(allowed_context[m.end():end]))
    return out


def find_unverified_short_forms(texts: Iterable[str], allowed_context: str) -> List[str]:
    by_act = _numbers_by_act(allowed_context)
    out: List[str] = []
    for t in texts:
        for m in _SHORT_CITE_RE.finditer(t or ""):
            short, number = _short_letters(m.group(1)), m.group(2).upper()
            acts = [a for a in by_act if short in _act_short_forms(a)]
            if acts:
                wrong = not any(number in by_act[a] for a in acts)
            else:          # not a source Act: flagged only if the number is another source Act's
                wrong = any(number in nums for nums in by_act.values())
            label = f"{m.group(1)} {number}"
            if wrong and label not in out:
                out.append(label)
    return out


# ── CPC Order / Rule ───────────────────────────────────────────────────────────
# "Order XXXIX Rule 1", "Order 39 Rules 1 and 2", "O. 39 r. 1", "O. XXXIX rr. 1-2",
# "आदेश 39 नियम 1". Compared as (order number, rule), so roman and arabic forms match
# each other: the corpus headings read "Order XXXIX Rule 1 (O. 39 r. 1)".

_RULE_NO = r"\d{1,3}(?-i:[A-Z]{0,2})"
_ORDER_RULE_RE = re.compile(
    r"(?:\border\b|(?<![A-Za-z])o\.|आदेश)\s*([ivxl]+|\d{1,2})\b(\s*-\s*a\b)?"
    r"(?:\s*\([^)\n]{0,30}\))?\s*[,.]?\s*"                      # "(commercial disputes)"
    r"(?:\brules?\b|(?<![A-Za-z])rr?\.|नियम)\s*"
    rf"({_RULE_NO}(?:\s*(?:,|&|\band\b|\bto\b|-|–|और|व)\s*{_RULE_NO})*)",
    re.IGNORECASE,
)
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50}


def _roman_to_int(roman: str) -> int:
    total = 0
    for ch, nxt in zip(roman, roman[1:] + " "):
        v = _ROMAN_VALUES[ch]
        total += -v if nxt in _ROMAN_VALUES and _ROMAN_VALUES[nxt] > v else v
    return total


def _int_to_roman(n: int) -> str:
    out = ""
    for v, s in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + s, n - v
    return out


def _rule_numbers(spec: str) -> List[str]:
    nums: List[str] = []
    for part in re.split(r"\s*(?:,|&|\band\b|और|व)\s*", spec, flags=re.IGNORECASE):
        rng = re.fullmatch(r"(\d+)\s*(?:-|–|to)\s*(\d+)", part.strip(), re.IGNORECASE)
        if rng and 0 < int(rng.group(2)) - int(rng.group(1)) <= 20:
            nums += [str(n) for n in range(int(rng.group(1)), int(rng.group(2)) + 1)]
        elif rng:
            nums += [rng.group(1), rng.group(2)]
        elif part.strip():
            nums.append(part.strip())
    return nums


def cited_order_rules(text: str) -> Set[tuple]:
    """{(order number, '-A' or '', rule)} cited in `text`."""
    out = set()
    for order, suffix_a, spec in _ORDER_RULE_RE.findall(text or ""):
        n = int(order) if order.isdigit() else _roman_to_int(order.upper())
        if not 0 < n <= 60:
            continue
        for rule in _rule_numbers(spec):
            out.add((n, "-A" if suffix_a else "", rule.upper()))
    return out


def find_unverified_order_rules(texts: Iterable[str], allowed_context: str) -> List[str]:
    """CPC 'Order X Rule N' citations in `texts` whose order and rule never appear in `allowed_context`."""
    allowed = cited_order_rules(allowed_context)
    cited: Set[tuple] = set()
    for t in texts:
        cited |= cited_order_rules(t)
    return [f"Order {_int_to_roman(n)}{a} Rule {r}" for n, a, r in sorted(cited - allowed)]


# ── Act names ──────────────────────────────────────────────────────────────────

_ACT_WORDS = ("Act", "Code", "Sanhita", "Adhiniyam")
_CONNECTORS = {"of", "and", "for", "on", "in", "to", "the", "at", "from", "&"}
_STOP = _CONNECTORS | {"act", "code", "sanhita", "adhiniyam"}
# Words that point back to an Act already named ("This Act", "the said Act", "such Code") instead of
# naming one: a reference, not a title (answer eval 2026-12-06 flagged "This Act" as an unknown Act).
_REFERENCES = {"this", "that", "these", "those", "such", "said", "same", "any", "every", "each",
               "which", "whose", "its", "their", "another", "other", "principal", "an", "a"}
_EN_ACT_RE = re.compile(r"\b(" + "|".join(_ACT_WORDS) + r")\b")
_YEAR_AFTER_RE = re.compile(r"^\s*,?\s*(?:of\s+)?((?:18|19|20)\d{2})\b")
# "Code on Wages", "Code of Civil Procedure": the name follows the word Code
_CODE_FORWARD_RE = re.compile(r"^\s+((?:of|on)\s+(?:[A-Z][A-Za-z'’-]*\s*(?:and\s+)?){1,4})")
_HI_ACT_RE = re.compile(r"([ऀ-ॿ][ऀ-ॿ\s]{0,60}?(?:अधिनियम|संहिता|एक्ट))\s*,?\s*((?:18|19|20)\d{2})?")
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z()'’.&-]*|&")


class ActMention(NamedTuple):
    name: str
    year: Optional[str]
    hindi: bool = False


def _words(name: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", name.lower())


def _keywords(name: str) -> Set[str]:
    return {w for w in _words(name) if w not in _STOP and not w.isdigit()}


def _initials(name: str) -> Set[str]:
    """Abbreviations an Act is known by: "Right to Information Act" -> {"rti", "ri"}."""
    words = [w for w in _words(name) if not w.isdigit() and w not in {"act", "code", "the"}]
    keys = [w for w in words if w not in _CONNECTORS]
    return {"".join(w[0] for w in words), "".join(w[0] for w in keys)} - {""}


def _run_initials(name: str) -> Set[str]:
    """Initials of each run of 2-4 consecutive title words: "Scheduled Castes and the Scheduled
    Tribes ..." -> {"sc", "st", ...}, so "SC/ST Act" matches that title."""
    words = [w for w in _words(name) if not w.isdigit() and w not in {"act", "code", "the"}
             and w not in _CONNECTORS]
    return {"".join(w[0] for w in words[i:j]) for i in range(len(words))
            for j in range(i + 2, min(i + 4, len(words)) + 1)}


def _clause_before(text: str, end: int, limit: int = 160) -> str:
    """Text just before `end`, cut at the last , . : ; or line break outside brackets."""
    seg = text[max(0, end - limit):end]
    depth = 0
    for i in range(len(seg) - 1, -1, -1):
        ch = seg[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            depth = max(0, depth - 1)
        elif depth == 0 and ch in ",.:;\n" and not (ch == "." and i > 0 and seg[i - 1].isupper()):
            return seg[i + 1:]          # (a "." right after a capital is an initial, as in "U.P.")
    return seg


def find_act_mentions(text: str) -> List[ActMention]:
    """Act names in `text` (English title-case names and Hindi अधिनियम/संहिता names)."""
    text = text or ""
    found: List[ActMention] = []
    for m in _EN_ACT_RE.finditer(text):
        tokens = _TOKEN_RE.findall(_clause_before(text, m.start()))
        name_tokens: List[str] = []
        for tok in reversed(tokens):
            if tok[0].isupper() or tok[0] == "(" or tok.lower() in _CONNECTORS:
                name_tokens.insert(0, tok)
            else:
                break
            if len(name_tokens) >= 14:
                break
        # official titles have no "the" (or "this", "said"...) in the middle: the name starts after the
        # last one ("Consider the Limitation Act" -> "Limitation Act", "Section 35 of This Act" -> nothing)
        # (one exception: "... Castes and the Scheduled Tribes ..." in the SC/ST Act 1989 title)
        for i in range(len(name_tokens) - 1, -1, -1):
            if (name_tokens[i].lower() == "the" and i >= 2 and name_tokens[i - 1].lower() == "and"
                    and i + 1 < len(name_tokens)
                    and name_tokens[i + 1].lower() in {t.lower() for t in name_tokens[:i - 1]}):
                continue
            if name_tokens[i].lower() == "the" or name_tokens[i].lower() in _REFERENCES - {"a", "an"}:
                name_tokens = name_tokens[i + 1:]
                break
        while name_tokens and (name_tokens[0].lower() in _CONNECTORS or name_tokens[0].lower() in _REFERENCES):
            name_tokens.pop(0)
        after = text[m.end():]
        if m.group(1) == "Code" and not name_tokens:
            fwd = _CODE_FORWARD_RE.match(after)
            if not fwd:
                continue                      # "the Code" on its own names nothing
            name = "Code " + " ".join(fwd.group(1).split())
            after = after[fwd.end():]
        elif not name_tokens:
            continue
        else:
            name = " ".join(name_tokens + [m.group(1)])
        year = _YEAR_AFTER_RE.match(after)
        found.append(ActMention(name, year.group(1) if year else None))
    for m in _HI_ACT_RE.finditer(text):
        found.append(ActMention(" ".join(m.group(1).split()), m.group(2), hindi=True))
    return found


def _matches(mention: ActMention, allowed: List[ActMention], context_words: Set[str]) -> bool:
    if mention.hindi:
        # Hindi name vs English titles: only the year can be compared. Without a year it can't
        # be matched, but if the sources name no Act at all it cannot have come from them.
        if mention.year is None:
            return bool(allowed)
        return any(a.year == mention.year for a in allowed)
    # popular short names ("POSH Act, 2013", "RERA Act"): same year as a source Act, or the
    # short name itself appears in the source text
    short = [w for w in re.findall(r"[A-Za-z]+", mention.name) if w.lower() not in _STOP]
    if len(short) == 1 and short[0].isupper() and len(short[0]) >= 2:
        if short[0].lower() in context_words or (mention.year and any(a.year == mention.year for a in allowed)):
            return True
    kw = _keywords(mention.name)
    abbrevs = {w for w in _words(mention.name) if w not in _STOP}
    # all-caps parts of the name ("SC/ST Act") may abbreviate a run of the title's words
    caps = {w.lower() for w in re.findall(r"[A-Za-z]+", mention.name) if w.isupper() and 2 <= len(w) <= 4}
    for a in allowed:
        if a.hindi or (mention.year and a.year and a.year != mention.year):
            continue
        akw = _keywords(a.name)
        if not akw:
            continue
        overlap = len(kw & akw) / max(1, min(len(kw), len(akw)))
        if overlap >= 0.6 or (abbrevs and abbrevs <= (_initials(a.name) | akw | (_run_initials(a.name) & caps))):
            return True
    return False


def find_unverified_acts(texts: Iterable[str], allowed_context: str) -> List[str]:
    """Act names in `texts` that match no Act named in `allowed_context`."""
    allowed = find_act_mentions(allowed_context)
    context_words = set(_words(allowed_context))
    out: List[str] = []
    for t in texts:
        for mention in find_act_mentions(t):
            label = mention.name + (f", {mention.year}" if mention.year else "")
            if label not in out and not _matches(mention, allowed, context_words):
                out.append(label)
    return out


# ── durations (time limits) ────────────────────────────────────────────────────

_UNITS = {
    "day": "day", "days": "day", "दिन": "day", "दिनों": "day",
    "week": "week", "weeks": "week", "सप्ताह": "week", "हफ्ते": "week", "हफ़्ते": "week", "हफ्तों": "week",
    "month": "month", "months": "month", "महीने": "month", "महीना": "month", "महीनों": "month", "माह": "month",
    "year": "year", "years": "year", "वर्ष": "year", "वर्षों": "year", "साल": "year",
    # Roman Hinglish questions: "3 saal se kaam kar raha tha"
    "din": "day", "dino": "day", "dinon": "day", "hafte": "week", "hafton": "week",
    "mahine": "month", "mahina": "month", "mahino": "month", "mahinon": "month", "saal": "year", "varsh": "year",
}
_DURATION_RE = re.compile(
    r"(\d{1,4})(?:\s*(?:-|–|to|से)\s*(\d{1,4}))?\s*("
    + "|".join(sorted((re.escape(u) for u in _UNITS), key=len, reverse=True)) + r")(?![A-Za-z])",
    re.IGNORECASE,
)


_SMALL = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_NUM_WORD = "|".join(sorted(list(_SMALL) + list(_TENS) + ["hundred"], key=len, reverse=True))
_NUM_WORDS_RE = re.compile(rf"\b(?:{_NUM_WORD})(?:(?:\s+|-)(?:and\s+)?(?:{_NUM_WORD}))*\b", re.IGNORECASE)


def _number_words_to_digits(text: str) -> str:
    """'thirty days' -> '30 days', 'one hundred and eighty days' -> '180 days', 'twenty-one' -> '21':
    statutes write time limits in words, answers usually in digits."""
    def value(m: re.Match) -> str:
        total = 0
        for w in re.split(r"[\s-]+", m.group(0).lower()):
            if w == "and":
                continue
            if w == "hundred":
                total = max(total, 1) * 100
            else:
                total += _SMALL.get(w, 0) + _TENS.get(w, 0)
        return str(total)
    return _NUM_WORDS_RE.sub(value, text or "")


def _durations(text: str):
    """[(as written, {(number, unit), ...})] for every duration in `text` (number words read as digits)."""
    out = []
    for m in _DURATION_RE.finditer(_number_words_to_digits(text)):
        unit = _UNITS[m.group(3).lower()]
        nums = {m.group(1)} | ({m.group(2)} if m.group(2) else set())
        out.append((m.group(0).strip(), {(n.lstrip("0") or "0", unit) for n in nums}))
    return out


_ORD_SMALL = {w: i for i, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
    "fifteenth sixteenth seventeenth eighteenth nineteenth".split(), 1)}
_ORD_TENS = {w: 10 * i for i, w in enumerate(
    "twentieth thirtieth fortieth fiftieth sixtieth seventieth eightieth ninetieth".split(), 2)}
_ORDINAL_RE = re.compile(
    rf"\b(?:(?:({'|'.join(_TENS)})[\s-]+)?({'|'.join(_ORD_SMALL)})|({'|'.join(_ORD_TENS)})|(\d{{1,3}})(?:st|nd|rd|th))"
    r"\s+(day|month|year)s?\b", re.IGNORECASE)


def _ordinal_periods(text: str) -> set:
    """{(number, unit)} for 'the seventh day', 'the 30th day', 'the twenty-first day' in a source: an answer's
    'within 7 days' restates Code on Wages s.17 'before the expiry of the seventh day' (answer eval 2026-12-07)."""
    out = set()
    for m in _ORDINAL_RE.finditer(text or ""):
        tens, small, ord_tens, digits, unit = (g.lower() if g else g for g in m.groups())
        n = int(digits) if digits else (_ORD_TENS[ord_tens] if ord_tens else _TENS.get(tens, 0) + _ORD_SMALL[small])
        out.add((str(n), unit))
    return out


_TIMES_RE = re.compile(r"[*×]|\s[xX]\s|\bmultiplied by\b|\btimes\b|गुणा")
_NUMBER_RE = re.compile(r"(?<![\d.,])\d+(?:\.\d+)?(?![\d.,])")
_LIST_MARK_RE = re.compile(r"^\s*(?:\d{1,2}[.)]|[-•*])\s+")


def _multiplied_durations(text: str, allowed: set, allowed_numbers: set) -> set:
    """{(number, unit)} worked out in `text` as "15 days' average pay * 3 = 45 days' average pay": a duration
    from the sources times numbers that are in the sources or the question. The irc70 answer of 2026-12-17
    was flagged for its correct "45 days". A wrong product or a number from nowhere allows nothing."""
    out = set()
    for line in _number_words_to_digits(text).split("\n"):
        parts = re.split(r"(?<![<>!=])=(?!=)", _LIST_MARK_RE.sub("", line))
        for left, right in zip(parts, parts[1:]):
            result = _DURATION_RE.match(right.strip())
            if not _TIMES_RE.search(left) or not result or result.group(2):
                continue
            unit = _UNITS[result.group(3).lower()]
            given = [pairs for _, pairs in _durations(left)]
            if not given or not any(u == unit for pairs in given for _, u in pairs) or \
                    not all(pairs <= allowed for pairs in given):
                continue
            numbers = _NUMBER_RE.findall(left)
            if len(numbers) < 2 or not all(n in allowed_numbers for n in numbers):
                continue
            product = 1.0
            for n in numbers:
                product *= float(n)
            if abs(product - float(result.group(1))) < 1e-9:
                out.add((result.group(1).lstrip("0") or "0", unit))
    return out


def find_unverified_durations(texts: Iterable[str], allowed_text: str) -> List[str]:
    """
    Durations ("15 days", "3-6 months", "30 दिनों") in `texts` that appear nowhere in
    `allowed_text` (the sources plus what the user told us). Guessed time limits are a
    legal risk: a wrong limitation period can cost the client the claim. An ordinal in the
    sources ("the seventh day") allows the same number of days, and so does a product worked out
    from a sourced duration ("15 days * 3 = 45 days", see _multiplied_durations).
    """
    allowed = _ordinal_periods(allowed_text)
    for _, pairs in _durations(allowed_text):
        allowed |= pairs
    texts = list(texts)
    numbers = set(_NUMBER_RE.findall(_number_words_to_digits(allowed_text)))
    for t in texts:
        allowed |= _multiplied_durations(t, allowed, numbers)
    out: List[str] = []
    for t in texts:
        for written, pairs in _durations(t):
            if not pairs <= allowed and written not in out:
                out.append(written)
    return out


# ── judgments named in an answer ───────────────────────────────────────────────
# Answers and drafts never cite case law: no judgment text is in their context (Indian Kanoon results
# are discovery links shown to the lawyer separately), so a case name can only come from the model's
# memory. Lower-case "v"/"vs" only, so "Order V Rule 1" is not a case name.
_PARTY = r"[A-Z][\w.&'()-]*(?:\s+(?:[A-Z][\w.&'()-]*|of|and|&))*"
_CASE_NAME = re.compile(rf"\b({_PARTY})\s+(?:v\.?|vs\.?|[Vv]ersus)\s+({_PARTY})")
_CASE_NAME_HI = re.compile(r"(\S+(?:\s+\S+){0,3})\s+बनाम\s+(\S+(?:\s+\S+){0,3})")


def find_case_names(texts: Iterable[str]) -> List[str]:
    """Judgments named in generated text ("State of X v. Y", "क बनाम ख"), as 'judgment named: ...'."""
    out: List[str] = []
    for t in texts:
        for rx in (_CASE_NAME, _CASE_NAME_HI):
            for m in rx.finditer(t or ""):
                name = " ".join(m.group(0).split())[:120]
                flag = f"judgment named: {name}"
                if flag not in out:
                    out.append(flag)
    return out


# ── the context answers may cite from ──────────────────────────────────────────

def research_context(state: dict) -> str:
    """
    Text a generated answer may cite from: corpus results (with their Act titles), statutory refs, user-cited
    and referenced sections, whole texts of retrieved sections. Indian Kanoon snippets are left out: a section number in a two-line headline of a
    judgment is not the statute's text, so it must not make that section "verified" (Kanoon = discovery only).
    """
    docs = list(state.get("research_results", [])) + list(state.get("ipc_sections", [])) \
        + list(state.get("cited_sections", [])) + list(state.get("referenced_sections", [])) \
        + list(state.get("whole_sections") or [])
    parts = []
    for r in docs:
        act = (r.get("metadata") or {}).get("act")
        if act:
            parts.append(f"Source: {act}.")
        parts.append(r.get("content", ""))
    return "\n".join(p for p in parts if p)
