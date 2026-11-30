"""
Verification Agent - NyayMitra 2.0
Checks confidence, detects hallucinations, adds disclaimers and sources.
"""
from backend.state import NyayMitraState, initial_state
from backend.config import CONFIDENCE_THRESHOLD
from backend.agents.schemas import VerificationOutput, to_state
from backend.agents.analysis import context_documents
from langsmith import traceable
import logging

logger = logging.getLogger("nyaymitra.verification")
from typing import List, Dict
import re


HALLUCINATION_PATTERNS = [
    r"section \d+ of ipc",
    r"section \d+ of bns",
    r"section \d+ of crpc",
    r"\d{4} scc \d+",
    r"air \d{4}",
]


def check_citation_format(text: str) -> List[str]:
    found = []
    for pattern in HALLUCINATION_PATTERNS:
        matches = re.findall(pattern, text.lower())
        found.extend(matches)
    return found


def calculate_confidence(
    research_results: List[Dict],
    kanoon_cases: List[Dict],
    final_response: str,
) -> float:
    score = 0.5

    if len(research_results) >= 5:
        score += 0.15
    elif len(research_results) >= 2:
        score += 0.08

    if len(kanoon_cases) >= 3:
        score += 0.15
    elif len(kanoon_cases) >= 1:
        score += 0.08

    if len(final_response) > 300:
        score += 0.10
    elif len(final_response) < 100:
        score -= 0.15


    citations = check_citation_format(final_response)
    if citations:
        score += min(0.10, len(citations) * 0.03)

    if any(word in final_response.lower() for word in [
        "verify", "consult", "lawyer", "dlsa", "legal aid", "official source"
    ]):
        score += 0.05

    return min(0.98, max(0.30, round(score, 2)))


MAX_SOURCES = 8


def _act_name(act: str) -> str:
    """"The Industrial Relations Code, 2020" -> "Industrial Relations Code, 2020"."""
    act = (act or "").strip()
    return act[4:] if act.lower().startswith("the ") else act


def source_label(metadata: Dict) -> str:
    """Human-readable name of one corpus document, from its metadata (never invented)."""
    m = metadata or {}
    doc_type = m.get("doc_type", "")
    act, section = _act_name(m.get("act", "")), (m.get("section") or "").strip()
    topic = (m.get("topic") or "").replace("_", " ").strip().capitalize()
    if doc_type == "statute_section" and act and section:
        label = f"{act} — Section {section}"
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
    jurisdiction = m.get("jurisdiction", "IN")
    if jurisdiction and jurisdiction != "IN":
        label += f" [{jurisdiction.removeprefix('IN-')} only]"
    if m.get("repealed_by"):
        label += f" (repealed {m.get('repealed_from', '')}; replaced by {_act_name(m['repealed_by'])})"
    return label


def build_sources_list(kanoon_cases: List[Dict], documents: List[Dict]) -> List[str]:
    """
    Sources the answer was grounded on: Kanoon discovery links first, then each
    corpus document given to the analysis (deduplicated, in prompt order).
    """
    sources: List[str] = []
    for case in kanoon_cases[:3]:
        url = case.get("url", "")
        title = case.get("title", "Unknown Case")
        if url:
            sources.append(f"{title} — {url} (Discovery only — verify before citing)")
    for doc in documents:
        label = source_label(doc.get("metadata") or {})
        if label not in sources:
            sources.append(label)
    sources = sources[:MAX_SOURCES]
    if not sources:
        sources.append("General legal knowledge — verify from official sources")
    return sources


@traceable(name="Verification Agent")
def verification_agent(state: NyayMitraState) -> dict:
    final_response = state.get("final_response", "")
    research_results = state.get("research_results", [])
    kanoon_cases = state.get("kanoon_cases", [])
    draft_document = state.get("draft_document", "")
    language = state.get("language", "en")

    # Calculate confidence
    confidence = calculate_confidence(
        research_results, kanoon_cases, final_response
    )

    # Check hallucination risk
    hallucination_detected = False
    citations_in_response = check_citation_format(final_response)
    if citations_in_response and not kanoon_cases and not research_results:
        hallucination_detected = True
    # Draft cites provisions that aren't in the retrieved legal context
    if state.get("draft_unverified_citations") or state.get("analysis_unverified_citations"):
        hallucination_detected = True
        confidence = min(confidence, 0.55)

    # Build sources
    # Name the documents the analysis was actually given (not just "the corpus")
    sources = build_sources_list(kanoon_cases, context_documents(state))
    kanoon_status = (state.get("source_status") or {}).get("indian_kanoon")
    if kanoon_status and kanoon_status != "ok":
        reason = {
            "not_configured": "not configured",
            "unavailable": "temporarily unavailable",
            "error": "returned an error",
        }.get(kanoon_status, kanoon_status)
        sources.append(f"Case-law search (Indian Kanoon) {reason} — no case law was searched for this answer")

    # Add disclaimer
    disclaimer_hi = "\n\n⚠️ अस्वीकरण: यह जानकारी सामान्य कानूनी मार्गदर्शन के लिए है। न्यायालय में उद्धृत करने से पहले आधिकारिक स्रोतों से सत्यापित करें।"
    disclaimer_en = "\n\n⚠️ Disclaimer: This information is for general legal guidance only. Verify from official sources before citing in court. Consult a qualified lawyer for specific advice."

    enhanced_response = final_response + (disclaimer_hi if language == "hi" else disclaimer_en)

    # Guardian's urgent alert goes first so it can't be missed
    urgent_alert = state.get("urgent_alert", "")
    if urgent_alert:
        enhanced_response = urgent_alert + "\n\n" + enhanced_response

    # Add sources
    if sources:
        sources_text = "\n\n📚 Sources:\n" + "\n".join(f"• {s}" for s in sources)
        enhanced_response += sources_text

    human_approval_needed = (
        confidence < CONFIDENCE_THRESHOLD or
        hallucination_detected or
        bool(draft_document)
    )

    logger.info(f"Verification: confidence={confidence} | Hallucination: {hallucination_detected} | Human approval: {human_approval_needed}")

    return to_state(VerificationOutput(
        confidence_score=confidence,
        hallucination_detected=hallucination_detected,
        human_approval_needed=human_approval_needed,
        approval_status="pending" if human_approval_needed else "not_required",
        verified_sources=sources,
        final_response=enhanced_response,
    ))


# ── Test ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    sys.path.insert(0, '.')

    test_state = initial_state(
        user_query="My landlord has not returned security deposit of Rs 50000 after 3 months",
        legal_domain="property",
        requested_actions=["research"],
        research_results=[
            {"content": "UP Urban Buildings Act - security deposit must be returned within 30 days"},
            {"content": "Section 406 IPC - Criminal breach of trust"}
        ],
        kanoon_cases=[
            {"title": "Ram vs Shyam 2020", "url": "https://indiankanoon.org/doc/123"}
        ],
        final_response="Based on UP Urban Buildings Act, landlord must return deposit within 30 days. Section 406 IPC applicable. Verify from official sources before citing in court.",
        next_steps=["Send legal notice", "File in Rent Control Court"],
    )

    result = verification_agent(test_state)
    print("\n" + "=" * 60)
    print("VERIFICATION AGENT TEST")
    print("=" * 60)
    print(f"Confidence score     : {result['confidence_score']}")
    print(f"Human approval needed: {result['human_approval_needed']}")
    print(f"Hallucination        : {result['hallucination_detected']}")
    print(f"\nSources:")
    for s in result["verified_sources"]:
        print(f"  - {s}")
    print(f"\nFinal response preview:")
    print(result["final_response"][:500])