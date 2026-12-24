"""
Names of corpus documents, built only from their metadata (never invented).

Shared by the analysis prompt (so the model knows which Act and section each
source text belongs to) and the sources list shown with every answer, so the
two always name a document the same way.
"""
import re
from typing import Dict, List


def act_name(act: str) -> str:
    """"The Industrial Relations Code, 2020" -> "Industrial Relations Code, 2020"."""
    act = (act or "").strip()
    return act[4:] if act.lower().startswith("the ") else act


def source_label(metadata: Dict, *, with_status: bool = True) -> str:
    """
    Human-readable name of one corpus document, e.g. "Industrial Relations Code,
    2020 — Section 70". `with_status` adds the jurisdiction and repeal notes (the
    analysis prompt carries those as separate [tags] instead).
    """
    m = metadata or {}
    doc_type = m.get("doc_type", "")
    act, section = act_name(m.get("act", "")), (m.get("section") or "").strip()
    topic = (m.get("topic") or "").replace("_", " ").strip().capitalize()
    if doc_type == "statute_section" and act and section:
        # schedule entries are stored as "Article 113" (Limitation Act, 1963)
        label = f"{act} — {section}" if section[0].isalpha() else f"{act} — Section {section}"
    elif doc_type == "ipc_section" and act and section:
        label = f"{act} — Section {section} (with BNS equivalent)"
    elif doc_type == "act" and act:
        curated = "curated" in (m.get("source_name") or "").lower()
        label = f"{act} — " + ("curated summary (unverified)" if curated else "summary")
    elif doc_type == "case_law":
        label = " ".join(x for x in (m.get("court", ""), m.get("date", "")) if x) or "Judgment"
    elif doc_type == "helplines":
        label = f"{topic} helplines" if topic else "Helplines"
    elif topic:
        label = f"Guidance: {topic}" + (f" — {act}" if act else "")
    else:
        label = m.get("source_name") or act or "NyayMitra legal corpus"
    if with_status:
        jurisdiction = m.get("jurisdiction", "IN")
        if jurisdiction and jurisdiction != "IN":
            label += f" [{jurisdiction.removeprefix('IN-')} only]"
        if m.get("repealed_by"):
            label += f" (repealed {m.get('repealed_from', '')}; replaced by {act_name(m['repealed_by'])})"
    return label


# ── Detail of one source, for the citation card under an answer ──────────────────
# Everything comes from the corpus document itself (metadata and its own text), never from the model.
# Notes our corpus files carry inside a section's text: a court's ruling or status ("[NOTE: ...]"), an
# India Code footnote (s.66A IT Act struck down), and an amendment NyayMitra applied (Motor Vehicles Act 2019).
_NOTE_RE = re.compile(r"\[(?:NOTE: |India Code footnote|Amended by|Substituted by|Inserted by|Omitted by)[^\]]*\]")
_REPEAL_RE = re.compile(r"\[Repealed[^\]]*\]")
MAX_EXCERPT_CHARS = 280
MAX_VERSION_CHARS = 220
MAX_NOTE_CHARS = 320


def _cut(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + " …"


def _body(content: str, metadata: Dict) -> str:
    """The document's text without its heading line ("Act — Section N: Title (part k/n)")."""
    lines = (content or "").split("\n")
    act = metadata.get("act") or ""
    if lines and act and (lines[0].startswith(act) or lines[0].startswith(act_name(act))):
        lines = lines[1:]
    return "\n".join(lines)


def _notes(text: str) -> List[str]:
    return [_cut(n.strip("[]").removeprefix("NOTE: "), MAX_NOTE_CHARS) for n in _NOTE_RE.findall(text)]


def source_detail(doc: Dict, parts: List[Dict] = ()) -> Dict:
    """
    The citation card of one corpus document: what it is (Act, section, title), what NyayMitra's copy says about
    its status (repeal, a court's ruling, an applied amendment: nothing is claimed when the copy says nothing),
    where the text comes from (`source_name`) and its opening words.

    parts: every chunk of the section in part order. A note can sit in any of them (IT Act s.66A: the
    struck-down footnote is in the third of three chunks, 2026-12-24), so the notes come from all parts and
    the opening words from the first; without parts only `doc` is read.
    """
    m = doc.get("metadata") or {}
    doc_type = m.get("doc_type", "")
    chunks = list(parts) or [doc]
    bodies = [_body(c.get("content") or "", c.get("metadata") or m) for c in chunks]
    notes = list(dict.fromkeys(n for b in bodies for n in _notes(b)))
    excerpt = _cut(_REPEAL_RE.sub("", _NOTE_RE.sub("", bodies[0])), MAX_EXCERPT_CHARS)
    topic = (m.get("topic") or "").replace("_", " ").strip()
    return {
        "label": source_label(m),
        "kind": {"statute_section": "provision", "ipc_section": "old_ipc"}.get(doc_type, "summary"),
        "act": act_name(m.get("act", "")),
        "section": (m.get("section") or "").strip(),
        "title": topic[:1].upper() + topic[1:],
        "jurisdiction": m.get("jurisdiction") or "IN",
        "repealed_by": act_name(m.get("repealed_by") or ""),
        "repealed_from": m.get("repealed_from") or "",
        "notes": notes,
        "excerpt": excerpt,
        "version": _cut(m.get("source_short") or m.get("source_name") or "", MAX_VERSION_CHARS),
    }


def source_details(documents: List[Dict], limit: int, corpus: List[Dict] = ()) -> List[Dict]:
    """Cards for the documents, one per source label (as in the sources list), in order. corpus: every indexed
    chunk, so a statute section's card reads all its parts (`source_detail`)."""
    from backend.rag.provisions import normalize_section, section_chunks
    out: List[Dict] = []
    for doc in documents:
        m = doc.get("metadata") or {}
        parts = section_chunks(m.get("act", ""), normalize_section(m.get("section", "")), corpus) \
            if corpus and m.get("doc_type") == "statute_section" and m.get("act") and m.get("section") else []
        card = source_detail(doc, parts)
        if all(c["label"] != card["label"] for c in out):
            out.append(card)
    return out[:limit]
