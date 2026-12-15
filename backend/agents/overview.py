"""
Overview Agent - NyayMitra 2.0

"What do we know so far?" is a question about the matter, not about the law. It is answered from what
is recorded (facts sheet, case files, timeline, deadlines, open contradictions) with no LLM call and
no legal search, so nothing can be invented. Found 2026-12-15 on the live site: the question was sent
to legal research and came back with unrelated sections of the Evidence Act.
"""
import logging
from datetime import datetime
from typing import List, Optional

from langsmith import traceable

from backend.agents.schemas import (
    CaseContradictions, CaseFacts, CaseLimitation, CaseTimeline, OverviewOutput, to_state,
)
from backend.state import NyayMitraState

logger = logging.getLogger("nyaymitra.overview")

# Session factory for reading the case; None = the app's database (tests set their own)
CASE_DB_FACTORY = None

TEXTS = {
    "en": {
        "summary": "What we know so far", "files": "Files on this case", "timeline": "Timeline",
        "deadlines": "Limitation deadlines (saved by you)", "differ": "Points where sources differ (open)",
        "next": "What you can do next",
        "facts": {"parties": "Parties", "dates": "Dates", "amounts": "Amounts", "place": "Place",
                  "events": "Events", "documents": "Documents", "client_goal": "Client wants", "other": "Other facts"},
        "status": {"processing": "still being read", "failed": "could not be read"},
        "pages": "{n} page(s)", "last_date": "last date {d}", "check_date": "check the date",
        "nothing": "Nothing is recorded for this matter yet.",
        "nothing_next": ["Describe the matter in the question box: who, what happened, when, where, and what the client wants.",
                         "Attach the FIR, notice, agreement or photos with the attach button."],
        "nothing_case": "To see a saved matter, select its case next to the question box.",
        "more_next": ["Add or correct a fact in your next message, or with Edit on the facts sheet.",
                      "Ask a legal question, for example what the next steps are."],
        "files_next": "To add facts from a file, open the case and choose \"Add to facts\" on the file.",
        "source_facts": "Facts sheet of this matter", "source_case": "Saved case: files, timeline and deadlines",
    },
    "hi": {
        "summary": "अब तक की जानकारी", "files": "इस मामले की फ़ाइलें", "timeline": "घटनाक्रम",
        "deadlines": "परिसीमा की अंतिम तिथियाँ (आपके द्वारा सहेजी गई)", "differ": "जहाँ स्रोतों में अंतर है (खुले)",
        "next": "आगे आप क्या कर सकते हैं",
        "facts": {"parties": "पक्षकार", "dates": "तिथियाँ", "amounts": "राशियाँ", "place": "स्थान",
                  "events": "घटनाएँ", "documents": "दस्तावेज़", "client_goal": "मुवक्किल क्या चाहता है", "other": "अन्य तथ्य"},
        "status": {"processing": "अभी पढ़ी जा रही है", "failed": "पढ़ी नहीं जा सकी"},
        "pages": "{n} पृष्ठ", "last_date": "अंतिम तिथि {d}", "check_date": "तिथि जाँचें",
        "nothing": "इस मामले में अभी कोई जानकारी दर्ज नहीं है।",
        "nothing_next": ["प्रश्न बॉक्स में मामला लिखें: कौन, क्या हुआ, कब, कहाँ, और मुवक्किल क्या चाहता है।",
                         "फ़ाइल जोड़ने वाले बटन से FIR, नोटिस, अनुबंध या फ़ोटो जोड़ें।"],
        "nothing_case": "सहेजा हुआ मामला देखने के लिए प्रश्न बॉक्स के पास उसे चुनें।",
        "more_next": ["अगले संदेश में या तथ्य सूची में जाकर कोई तथ्य जोड़ें या सुधारें।",
                      "कानूनी प्रश्न पूछें, जैसे कि अगले कदम क्या हैं।"],
        "files_next": "फ़ाइल से तथ्य जोड़ने के लिए मामला खोलें और फ़ाइल पर \"तथ्यों में जोड़ें\" चुनें।",
        "source_facts": "इस मामले की तथ्य सूची", "source_case": "सहेजा गया मामला: फ़ाइलें, घटनाक्रम और अंतिम तिथियाँ",
    },
}
MAX_EVENTS = 12


def _show_date(iso: str) -> str:
    """2026-03-05 -> 05-03-2026; partial dates as they are."""
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d-%m-%Y")
    except ValueError:
        return iso


def _load_case(case_id: str, user_id: str) -> Optional[dict]:
    """What the case holds besides the facts sheet (None without a case, or if it can't be read)."""
    if not case_id:
        return None
    try:
        from backend.case_files.service import file_name
        from backend.database.models import Case, CaseFile
        if CASE_DB_FACTORY is not None:
            factory = CASE_DB_FACTORY
        else:
            from backend.database.connection import get_db_factory
            factory = get_db_factory()
        db = factory()
        try:
            case = db.query(Case).filter(Case.id == case_id, Case.user_id == user_id).first()
            if case is None:
                return None
            files = db.query(CaseFile).filter(CaseFile.case_id == case_id, CaseFile.user_id == user_id) \
                .order_by(CaseFile.created_at).all()
            return {
                "files": [{"name": file_name(f), "status": f.status, "pages": f.page_count or 0} for f in files],
                "events": CaseTimeline.model_validate(case.timeline or {}).events,
                "deadlines": CaseLimitation.model_validate(case.limitation or {}).deadlines,
                "differ": [c for c in CaseContradictions.model_validate(case.contradictions or {}).items
                           if c.status == "open"],
            }
        finally:
            db.close()
    except Exception as e:
        logger.warning("Case details unavailable: %s", type(e).__name__)
        return None


def _block(heading: str, lines: List[str]) -> str:
    return f"**{heading}**\n" + "\n".join(f"- {' '.join(x.split())}" for x in lines)


@traceable(name="Overview Agent")
def overview_agent(state: NyayMitraState) -> dict:
    t = TEXTS["hi" if state.get("language") == "hi" else "en"]
    facts = CaseFacts.model_validate(state.get("case_facts") or {})
    case = _load_case(state.get("case_id", ""), state.get("user_id", "")) or {}
    files, events = case.get("files") or [], case.get("events") or []
    deadlines, differ = case.get("deadlines") or [], case.get("differ") or []

    parts: List[str] = []
    if facts.summary:
        parts.append(f"**{t['summary']}**\n{' '.join(facts.summary.split())}")
    for category, label in t["facts"].items():
        items = [f"{i.text} ({i.ref})" if i.ref else i.text for i in facts.items if i.category == category]
        if items:
            parts.append(_block(label, items))
    if files:
        parts.append(_block(t["files"], [
            f"{f['name']}: " + (t["status"].get(f["status"]) or t["pages"].format(n=f["pages"])) for f in files]))
    if events:
        parts.append(_block(t["timeline"], [
            f"{_show_date(e.date)}: {e.text}" + (f" ({t['check_date']})" if e.uncertain else "")
            for e in events[-MAX_EVENTS:]]))
    if deadlines:
        parts.append(_block(t["deadlines"], [
            f"{d.proceeding}: {t['last_date'].format(d=_show_date(d.last_date))} (Limitation Act, Article {d.article})" for d in deadlines]))
    if differ:
        parts.append(_block(t["differ"], [c.text for c in differ]))

    if parts:
        steps = ([t["files_next"]] if files and not facts.items else []) + t["more_next"]
    else:
        parts.append(t["nothing"])
        steps = t["nothing_next"] + ([] if state.get("case_id") else [t["nothing_case"]])
    parts.append(_block(t["next"], steps))

    sources = ([t["source_facts"]] if facts.items or facts.summary else []) \
        + ([t["source_case"]] if files or events or deadlines or differ else [])
    return to_state(OverviewOutput(final_response="\n\n".join(parts), next_steps=steps, verified_sources=sources))
