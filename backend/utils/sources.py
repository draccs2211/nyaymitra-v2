"""
Names of corpus documents, built only from their metadata (never invented).

Shared by the analysis prompt (so the model knows which Act and section each
source text belongs to) and the sources list shown with every answer, so the
two always name a document the same way.
"""
from typing import Dict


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
