"""
Dates as written in Indian legal documents -> ISO ("YYYY-MM-DD", "YYYY-MM" or "YYYY").

Deterministic (no LLM): numeric dates are day-first (05/03/2026 = 5 March 2026, the Indian
convention), month names in English or Hindi, Devanagari digits. Anything else -> None, and
the caller decides (e.g. the timeline marks the event for checking).
"""
import re
from datetime import date
from typing import List, Optional, Tuple

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_MONTHS = {
    # English (full and short)
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
    "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9, "october": 10, "oct": 10, "november": 11, "nov": 11,
    "december": 12, "dec": 12,
    # Hindi (common spellings)
    "जनवरी": 1, "फरवरी": 2, "फ़रवरी": 2, "मार्च": 3, "अप्रैल": 4, "अप्रेल": 4, "मई": 5, "जून": 6,
    "जुलाई": 7, "अगस्त": 8, "सितंबर": 9, "सितम्बर": 9, "अक्टूबर": 10, "अक्तूबर": 10,
    "नवंबर": 11, "नवम्बर": 11, "दिसंबर": 12, "दिसम्बर": 12,
}
_MONTH_RE = "|".join(sorted((re.escape(m) for m in _MONTHS), key=len, reverse=True))
_ORD = r"(?:st|nd|rd|th)?"

_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_NUMERIC = re.compile(r"^(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4}|\d{2})$")
_SEP = r"[\s\-/.,]*"
_DAY_MONTH_YEAR = re.compile(rf"^(\d{{1,2}}){_ORD}{_SEP}(?:of\s+)?({_MONTH_RE}){_SEP}(\d{{4}})$", re.I)
_MONTH_DAY_YEAR = re.compile(rf"^({_MONTH_RE}){_SEP}(\d{{1,2}}){_ORD}{_SEP}(\d{{4}})$", re.I)
_MONTH_YEAR = re.compile(rf"^({_MONTH_RE}){_SEP}(\d{{4}})$", re.I)
_YEAR = re.compile(r"^(\d{4})$")
_PARTIAL_ISO = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def _clean(text: str) -> str:
    t = (text or "").translate(_DEVANAGARI_DIGITS)
    t = re.sub(r"^(?:dated|date|dt\.?|on|दिनांक|तारीख|दि\.)\s*[:\-]?\s*", "", t.strip(), flags=re.I)
    return " ".join(t.strip(" .,;:()").split())


def _iso(y: int, m: Optional[int] = None, d: Optional[int] = None) -> Optional[str]:
    if not 1800 <= y <= 2200:
        return None
    if m is None:
        return f"{y:04d}"
    if not 1 <= m <= 12:
        return None
    if d is None:
        return f"{y:04d}-{m:02d}"
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _year(s: str) -> int:
    y = int(s)
    if len(s) == 2:                       # "05/03/26": 2000s up to 2069, else 1900s
        y += 2000 if y < 70 else 1900
    return y


def parse_date(text: str) -> Optional[str]:
    """ISO form of a date as written, or None if it isn't a plain date."""
    t = _clean(text)
    if not t:
        return None
    if m := _ISO.match(t):
        return _iso(int(m[1]), int(m[2]), int(m[3]))
    if m := _NUMERIC.match(t):
        return _iso(_year(m[3]), int(m[2]), int(m[1]))           # day first
    if m := _DAY_MONTH_YEAR.match(t):
        return _iso(int(m[3]), _MONTHS[m[2].lower()], int(m[1]))
    if m := _MONTH_DAY_YEAR.match(t):
        return _iso(int(m[3]), _MONTHS[m[1].lower()], int(m[2]))
    if m := _MONTH_YEAR.match(t):
        return _iso(int(m[2]), _MONTHS[m[1].lower()])
    if m := _YEAR.match(t):
        return _iso(int(m[1]))
    return None


_IN_TEXT = re.compile(
    rf"(?<![\d/.\-])(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}\s*[/.\-]\s*\d{{1,2}}\s*[/.\-]\s*\d{{4}}"
    rf"|\d{{1,2}}{_ORD}\s+(?:of\s+)?(?:{_MONTH_RE})[\s,.]+\d{{4}}|(?:{_MONTH_RE})\s+\d{{1,2}}{_ORD}[\s,]+\d{{4}})(?!\d)", re.I)


def dates_in(text: str) -> List[Tuple[str, str]]:
    """Every full date written in a text: (as written, ISO)."""
    found = []
    for m in _IN_TEXT.finditer((text or "").translate(_DEVANAGARI_DIGITS)):
        iso = parse_date(m.group())
        if iso and len(iso) == 10:
            found.append((m.group(), iso))
    return found


def valid_partial_iso(value: str) -> bool:
    """"YYYY", "YYYY-MM" or "YYYY-MM-DD" naming a real date."""
    v = (value or "").strip()
    if not _PARTIAL_ISO.match(v):
        return False
    parts = [int(p) for p in v.split("-")]
    return _iso(*parts) == v


def years_in(text: str) -> set:
    """Four-digit years written in a text (Devanagari digits too)."""
    return set(re.findall(r"(?<!\d)(1[89]\d\d|2[01]\d\d)(?!\d)", (text or "").translate(_DEVANAGARI_DIGITS)))
