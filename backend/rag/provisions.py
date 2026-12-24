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


def _statute_acts(docs: List[dict]) -> List[str]:
    """The Acts that have statute sections in docs, in corpus order."""
    return list(dict.fromkeys(m["act"] for m in ((d.get("metadata") or {}) for d in docs)
                              if m.get("act") and m.get("doc_type") == "statute_section"))


def acts_in_library(names: List[str], docs: List[dict]) -> List[str]:
    """The corpus Acts (with their sections, not only a note about them) among the named ones."""
    index = _index_of(docs)
    held = list(index.statute_acts) if index else _statute_acts(docs)
    return list(dict.fromkeys(a for a in (resolve_act(n, held) for n in names) if a))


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
    # articles of the Constitution: "Article 21", "Art. 21A", "अनुच्छेद 226" -> "ARTICLE21"
    am = re.match(r"(?i)^\s*(?:article|art\.?|अनुच्छेद)\s*(\d{1,3}[a-z]{0,3})\s*$", raw)
    if am:
        return f"ARTICLE{am.group(1).upper()}"
    # the Act's short form glued to the number: "BNS 303", "IPC 420", "B.N.S.S. 483", "CrPC s. 438" (lawyer test 2026-12-15:
    # the orchestrator gave section "BNS 303", the lookup found nothing and the answer took 303 for murder)
    raw = re.sub(r"^\s*(?=\S*[A-Z]\S*[A-Z])[A-Za-z./&]{2,10}\s+(?=(?:section\b|sec\b\.?|s\.|धारा)?\s*\d)", "", raw)
    # word boundaries: "Second Schedule" must not lose its "Sec"
    s = re.sub(r"(?i)^\s*(section\b|sec\b\.?|s\.|धारा)\s*", "", raw).strip()
    return s.upper().replace(" ", "")


def _part_number(doc: dict) -> int:
    m = _PART.search((doc.get("content") or "").split("\n", 1)[0])
    return int(m.group(1)) if m else 0


class CorpusIndex:
    """
    Lookups over the whole corpus, built once per index load (`hybrid_rag.corpus_docs()`): a question
    looks up 15-25 sections, and each scan of the ~12,000 chunks normalised every chunk's section label.
    Gives exactly what the scans give: same chunks, same order (corpus order, then part number).
    """
    __slots__ = ("size", "sections", "acts", "statute_acts")

    def __init__(self, docs: List[dict]):
        self.size = len(docs)
        groups: Dict[Tuple[Optional[str], str], List[dict]] = {}
        for d in docs:
            m = d.get("metadata") or {}
            groups.setdefault((m.get("act"), normalize_section(m.get("section", ""))), []).append(d)
        self.sections = {k: tuple(sorted(v, key=_part_number)) for k, v in groups.items()}
        self.acts = sorted({(d.get("metadata") or {}).get("act", "") for d in docs} - {""})
        self.statute_acts = tuple(_statute_acts(docs))


class CorpusDocs(list):
    """The corpus chunk list from `hybrid_rag.corpus_docs()`, carrying its CorpusIndex. Any other list of
    docs (tests, a slice, a filtered list) is scanned as before."""
    __slots__ = ("index",)

    def __init__(self, docs, index: CorpusIndex):
        super().__init__(docs)
        self.index = index


def _index_of(docs) -> Optional[CorpusIndex]:
    index = getattr(docs, "index", None)
    return index if isinstance(index, CorpusIndex) and len(docs) == index.size else None


def section_chunks(act: str, section: str, docs: List[dict]) -> List[dict]:
    """Chunks of one section of one Act, in part order (docs: {'id','content','metadata'})."""
    index = _index_of(docs)
    if index is not None:
        return list(index.sections.get((act, section), ()))
    hits = [d for d in docs
            if (d.get("metadata") or {}).get("act") == act
            # spaces ignored: corpus "Article 113" == cited "ARTICLE113" (normalize_section)
            and normalize_section((d.get("metadata") or {}).get("section", "")) == section]
    return sorted(hits, key=_part_number)


# Characters of one section put into the analysis prompt: ~98% of the corpus' sections fit whole. Was 3200 (90%) until
# 2026-12-16: the divisor for gratuity is in the last lines of Code on Social Security s.53 (6,700 characters) and never
# reached the prompt. The relevance check keeps 2-3 provisions on average, so there is room.
MAX_SECTION_CHARS = 7000
_PART_HEADING = re.compile(r"\(part \d+/\d+\)\s*$")


def join_parts(chunks: List[dict]) -> str:
    """
    One text from a section's chunks (in part order): the heading and a status note once, the lines two
    neighbouring chunks share (the loader's overlap) once, "[...]" where a part is left out.
    """
    out: List[str] = []
    note, previous = "", None
    for chunk in chunks:
        lines = (chunk.get("content") or "").split("\n")
        number = _part_number(chunk)
        if previous is None:
            out = lines
            note = lines[1] if len(lines) > 1 and lines[1].startswith("[NOTE:") else ""
        else:
            if _PART_HEADING.search(lines[0]):
                lines = lines[1:]
            if note and lines and lines[0] == note:
                lines = lines[1:]
            if number == previous + 1:
                shared = next((k for k in range(min(len(lines), len(out)), 0, -1) if out[-k:] == lines[:k]), 0)
                lines = lines[shared:]
            else:
                out.append("[...]")
            out = out + lines
        previous = number
    return "\n".join(out)


def section_text(chunks: List[dict], keep: List[str] = (), max_chars: int = MAX_SECTION_CHARS) -> str:
    """
    The section's text from its chunks, whole when it fits in max_chars. A longer section gives the parts
    in `keep` (the ids retrieval found) first, then the others from the start, as many as fit.
    """
    # Measured on the joined text: each chunk repeats the heading and the lines it shares with its
    # neighbour, so the chunks of BNS s.303 add up to 9,495 characters for 5,930 of text. Counted
    # chunk by chunk, s.303(2), the punishment, was left out (lawyer test 2026-12-15: "BNS 303" got
    # the punishment for murder from a curated IPC 302 note in the same prompt).
    chosen: List[dict] = []
    for chunk in sorted(chunks, key=lambda c: (c.get("id") not in keep, _part_number(c))):
        if chosen and len(join_parts(sorted(chosen + [chunk], key=_part_number))) > max_chars:
            continue
        chosen.append(chunk)
    return join_parts(sorted(chosen, key=_part_number))


def whole_sections(results: List[dict], docs: List[dict]) -> List[dict]:
    """
    For every statute section in `results` that the corpus `docs` hold in several chunks: one document with
    the section's text (`section_text`). Found 2026-12-15 on the live site: Code on Wages s.45 was retrieved,
    but not the chunk with sub-section (6), so the answer asked which limitation period applies.
    """
    retrieved: Dict[Tuple[str, str], List[dict]] = {}
    for d in results:
        m = d.get("metadata") or {}
        if m.get("doc_type") == "statute_section" and m.get("act") and m.get("section"):
            retrieved.setdefault((m["act"], m["section"]), []).append(d)
    out = []
    for (act, section), found in retrieved.items():
        chunks = section_chunks(act, normalize_section(section), docs)
        if len(chunks) > 1:
            out.append({"id": found[0]["id"], "metadata": found[0]["metadata"], "source": "section",
                        "content": section_text(chunks, keep=[d["id"] for d in found])})
    return out


# "section 4", "sections 9", "sub-section (2) of section 5" -> "4", "9", "5". A reference followed by
# "of the ..." / "of that ..." names another Act ("section 125 of the Code of Criminal Procedure") and is
# skipped; "of this Act" is the same Act. Footnote forms ("s. 8") are not read.
_SECTION_REF = re.compile(r"(?i)\bsections?\s+(\d{1,3}[a-z]{0,2})\b((?:\s*\(\w{1,4}\))*)(\s*,?\s*of\s+(?:the|that)\b)?")
MAX_REFERENCED_SECTIONS = 2


def section_references(text: str) -> List[str]:
    """Section numbers of the same Act that a provision's text refers to, in order, without repeats."""
    out: List[str] = []
    for m in _SECTION_REF.finditer(text or ""):
        number = m.group(1).upper()
        if not m.group(3) and number not in out:
            out.append(number)
    return out


def referenced_sections(shown: List[dict], docs: List[dict], exclude: List[dict] = (),
                        limit: int = MAX_REFERENCED_SECTIONS) -> List[dict]:
    """
    Sections of the same Act that the statute sections in `shown` refer to by number (e.g. Senior Citizens
    Act s.5(1): "An application for maintenance under section 4") anywhere in the section's corpus text,
    as their first chunk from the corpus
    `docs`, tagged source "reference" and referenced_by. A section already in `shown` or `exclude` is skipped,
    so is one not in the corpus (nothing is guessed). Found 2026-12-07: s.5 reached the answer, s.4 not.
    """
    have = {((d.get("metadata") or {}).get("act"), normalize_section((d.get("metadata") or {}).get("section", "")))
            for d in list(shown) + list(exclude)}
    out: List[dict] = []
    for d in shown:
        m = d.get("metadata") or {}
        if m.get("doc_type") != "statute_section" or not m.get("act") or not m.get("section"):
            continue
        # the whole section, not just the chunk shown: s.5 has 8 parts and "under section 4" is in part 1
        whole = section_chunks(m["act"], normalize_section(m["section"]), docs)
        text = "\n".join(c.get("content", "") for c in whole) or d.get("content", "")
        for number in section_references(text):
            key = (m["act"], normalize_section(number))
            if key in have:
                continue
            have.add(key)
            chunks = section_chunks(m["act"], key[1], docs)
            if chunks:
                out.append({**chunks[0], "source": "reference", "referenced_by": f"s.{m['section']}"})
                if len(out) >= limit:
                    return out
    return out


def lookup_cited(provisions: List[dict], docs: List[dict]) -> Tuple[List[dict], List[str]]:
    """-> (chunks of every resolved provision, 'Act s.N' labels that are not in the corpus)."""
    index = _index_of(docs)
    corpus_acts = list(index.acts) if index else sorted({(d.get("metadata") or {}).get("act", "") for d in docs} - {""})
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
        if not chunks and act and re.fullmatch(r"\d{1,3}[A-Z]{0,3}", section):
            # an Act numbered in articles only (the Constitution): "21" = "Article 21"
            chunks = section_chunks(act, f"ARTICLE{section}", docs)
        if chunks:
            found += [{**c, "source": "exact"} for c in chunks]
        else:
            om = re.fullmatch(r"ORDER([IVXL]+(?:-A)?)RULE(\w+)", section)
            am = re.fullmatch(r"ARTICLE(\w+)", section)
            label = (f"Order {om.group(1)} Rule {om.group(2)}" if om
                     else f"Article {am.group(1)}" if am else f"s.{section}")
            unresolved.append(f"{p.get('act') or 'unknown Act'} {label}")
    return found, unresolved
