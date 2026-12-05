"""
Exact lookup of provisions the user cites ("BNS 318", "section 6 of the RTI Act").

The orchestrator (LLM) extracts {act, section} pairs with the Act's full official name;
this module resolves that name to an Act in the corpus and returns the section's
chunks in order. Nothing is guessed: an Act or section not in the corpus is reported
as unresolved so analysis can say it was not verified.
"""
import difflib
import re
from typing import Dict, List, Optional, Tuple

MAX_CITED_PROVISIONS = 5

_YEAR = re.compile(r"\b(1[89]\d\d|20\d\d)\b")
_PART = re.compile(r"\(part (\d+)/\d+\)")


def _norm(name: str) -> str:
    s = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    s = re.sub(r"^\s*the\s+", "", s)
    return " ".join(s.split())


def _split_year(name: str) -> Tuple[str, Optional[str]]:
    n = _norm(name)
    m = _YEAR.search(n)
    return (" ".join(_YEAR.sub(" ", n).split()), m.group(1) if m else None)


def resolve_act(name: str, corpus_acts: List[str], cutoff: float = 0.85) -> Optional[str]:
    """Corpus Act name for an LLM-supplied Act name, or None. Years must agree when both given."""
    if not name:
        return None
    target, year = _split_year(name)
    if not target:
        return None
    candidates: Dict[str, str] = {}
    for act in corpus_acts:
        base, act_year = _split_year(act)
        if year and act_year and year != act_year:
            continue
        if _norm(act) == _norm(name) or base == target:
            return act
        candidates[base] = act
    close = difflib.get_close_matches(target, list(candidates), n=1, cutoff=cutoff)
    return candidates[close[0]] if close else None


# CPC First Schedule: "Order 39 Rule 1", "O. XXXIX r. 1", "Order 39, Rules 1" -> "ORDERXXXIXRULE1"
_ORDER_RULE = re.compile(r"(?i)^\s*(?:order|o)\s*\.?\s*([ivxl]+|\d{1,2})\s*(-?\s*a)?\s*[,.]?\s*"
                         r"(?:rules?|r)\s*\.?\s*(\d{1,3}[a-z]{0,2})\s*$")
_ROMAN = [(50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]


def _to_roman(n: int) -> str:
    out = ""
    for value, sym in _ROMAN:
        while n >= value:
            out, n = out + sym, n - value
    return out


def normalize_section(section: str) -> str:
    raw = str(section or "")
    m = _ORDER_RULE.match(raw)
    if m:
        order = m.group(1).upper()
        if order.isdigit():
            order = _to_roman(int(order))
        return f"ORDER{order}{'-A' if m.group(2) else ''}RULE{m.group(3).upper()}"
    # word boundaries: "Second Schedule" must not lose its "Sec"
    s = re.sub(r"(?i)^\s*(section\b|sec\b\.?|s\.|धारा)\s*", "", raw).strip()
    return s.upper().replace(" ", "")


def section_chunks(act: str, section: str, docs: List[dict]) -> List[dict]:
    """Chunks of one section of one Act, in part order (docs: {'id','content','metadata'})."""
    hits = [d for d in docs
            if (d.get("metadata") or {}).get("act") == act
            # spaces ignored: corpus "Article 113" == cited "ARTICLE113" (normalize_section)
            and normalize_section((d.get("metadata") or {}).get("section", "")) == section]

    def part(d):
        m = _PART.search(d.get("content", "").split("\n", 1)[0])
        return int(m.group(1)) if m else 0
    return sorted(hits, key=part)


def lookup_cited(provisions: List[dict], docs: List[dict]) -> Tuple[List[dict], List[str]]:
    """-> (chunks of every resolved provision, 'Act s.N' labels that are not in the corpus)."""
    corpus_acts = sorted({(d.get("metadata") or {}).get("act", "") for d in docs} - {""})
    found: List[dict] = []
    unresolved: List[str] = []
    seen = set()
    for p in provisions[:MAX_CITED_PROVISIONS]:
        section = normalize_section(p.get("section", ""))
        if not section:
            continue
        act = resolve_act(p.get("act", ""), corpus_acts)
        key = (act or p.get("act", ""), section)
        if key in seen:
            continue
        seen.add(key)
        chunks = section_chunks(act, section, docs) if act else []
        if chunks:
            found += [{**c, "source": "exact"} for c in chunks]
        else:
            om = re.fullmatch(r"ORDER([IVXL]+(?:-A)?)RULE(\w+)", section)
            label = f"Order {om.group(1)} Rule {om.group(2)}" if om else f"s.{section}"
            unresolved.append(f"{p.get('act') or 'unknown Act'} {label}")
    return found, unresolved
