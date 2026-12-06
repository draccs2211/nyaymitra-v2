"""
Limitation Act, 1963: the Schedule's Articles and plain date arithmetic, from the corpus text
(data/legal_corpus/limitation_1963.md). No legal judgment here:

- which Article (and which of its periods) applies is chosen by the lawyer (the AI may suggest);
- the last date is counted from the start date the lawyer confirms, the start day excluded as
  s.12(1) says ("the day from which such period is to be reckoned, shall be excluded"):
  N days/months/years after the start date;
- sections 4-24 (exclusions, extensions, acknowledgment...) are NOT applied: they are listed for
  the lawyer to check, with their titles from the corpus.
"""
import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CORPUS_FILE = Path(__file__).resolve().parents[1] / "data" / "legal_corpus" / "limitation_1963.md"
CHECK_SECTIONS = range(4, 25)          # ss.4-24: computation, exclusions, extensions, fresh periods

_WORDS = {"one": 1, "two": 2, "three": 3, "six": 6, "seven": 7, "ten": 10, "twelve": 12,
          "fifteen": 15, "thirty": 30, "sixty": 60, "ninety": 90}
_PERIOD = re.compile(r"\[?\s*([A-Za-z]+)\s+(day|days|month|months|year|years)\s*\]?", re.I)


@dataclass
class Period:
    text: str                       # as in the Schedule, e.g. "Thirty days"
    count: Optional[int]            # None when it can't be counted automatically
    unit: str                       # "days" | "months" | "years"


@dataclass
class Article:
    number: str
    title: str
    division: str                   # "The Schedule ..., First Division — Suits; Part I — ..."
    description: str
    period_text: str
    periods: List[Period] = field(default_factory=list)
    time_from: str = ""


def _parse_periods(text: str) -> List[Period]:
    out = []
    for word, unit in _PERIOD.findall(text or ""):
        unit = unit.lower().rstrip("s") + "s"
        out.append(Period(text=f"{word.capitalize()} {unit if _WORDS.get(word.lower()) != 1 else unit[:-1]}",
                          count=_WORDS.get(word.lower()), unit=unit))
    return out


@lru_cache(maxsize=1)
def _corpus() -> Tuple[Dict[str, Article], Dict[str, str]]:
    text = CORPUS_FILE.read_text(encoding="utf-8").replace("\r\n", "\n")
    articles: Dict[str, Article] = {}
    for m in re.finditer(r"^## Article (\d+) — ([^\n]*)\n(.*?)(?=^## |\Z)", text, re.M | re.S):
        lines = [ln.strip() for ln in m.group(3).strip().splitlines() if ln.strip()]
        fields = {}
        for ln in lines[1:]:
            key, sep, value = ln.partition(": ")
            if sep:
                fields[key] = value.strip()
        period_text = fields.get("Period of limitation", "")
        articles[m.group(1)] = Article(
            number=m.group(1), title=m.group(2).strip(), division=lines[0] if lines else "",
            description=fields.get("Description", ""), period_text=period_text,
            periods=_parse_periods(period_text), time_from=fields.get("Time from which period begins to run", ""))
    sections = {m.group(1): m.group(2).strip()
                for m in re.finditer(r"^## Section (\d+[A-Z]?) — ([^\n]*)", text, re.M)}
    return articles, sections


def articles() -> Dict[str, Article]:
    return _corpus()[0]


def get_article(number: str) -> Optional[Article]:
    return articles().get(str(number).strip().lstrip("0") or "0")


def section_title(number: str) -> str:
    return _corpus()[1].get(str(number), "")


def check_sections() -> List[dict]:
    """Sections the lawyer should check before relying on a counted date (titles from the corpus)."""
    return [{"section": str(n), "title": section_title(str(n))} for n in CHECK_SECTIONS if section_title(str(n))]


def _add_months(start: date, months: int) -> date:
    y, m = divmod(start.month - 1 + months, 12)
    year, month = start.year + y, m + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def last_date(start: date, period: Period) -> Optional[date]:
    """Last day of the period counted from `start`, start day excluded (s.12(1)): start + period.
    31 Jan + 1 month -> 28/29 Feb; 29 Feb + 1 year -> 28 Feb. None if the period can't be counted."""
    if period.count is None:
        return None
    if period.unit == "days":
        return start + timedelta(days=period.count)
    if period.unit == "months":
        return _add_months(start, period.count)
    return _add_months(start, 12 * period.count)


def article_payload(a: Article) -> dict:
    return {"number": a.number, "title": a.title, "division": a.division, "description": a.description,
            "period_text": a.period_text, "time_from": a.time_from,
            "periods": [{"text": p.text, "countable": p.count is not None} for p in a.periods]}
