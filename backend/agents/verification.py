"""
Verification Agent - NyayMitra 2.0
Checks confidence, detects hallucinations, adds disclaimers and sources.
"""
from backend.state import NyayMitraState, initial_state
from backend.config import CONFIDENCE_THRESHOLD
from backend.agents.schemas import VerificationOutput, to_state
from backend.agents.analysis import context_documents
from backend.agents.guardian import build_lawyer_alert
from backend.utils.sources import source_details, source_label  # noqa: F401  (source_label re-exported for callers/tests)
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
    law_match: str = "",
) -> float:
    score = 0.5

    # The relevance check says whether law was found. Counting documents punished a precise answer: the one
    # section that decides the question went to review, five unrelated chunks did not (2026-12-16).
    if law_match:
        score += 0.15 if law_match == "found" else 0.0
    elif len(research_results) >= 5:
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


MAX_CASE_LAW = 3
MAX_SNIPPET_CHARS = 300


def case_law_links(kanoon_cases: List[Dict]) -> List[Dict[str, str]]:
    """Indian Kanoon judgments shown with the answer (discovery only). Kept out of the sources list
    and the answer text: Indian Kanoon's API terms require their unaltered "powered by IKanoon" logo
    on top of their results, which the UI shows above this list."""
    links = []
    for case in kanoon_cases:
        if case.get("url") and len(links) < MAX_CASE_LAW:
            link = {k: str(case.get(k) or "") for k in ("title", "court", "date", "url")}
            # Indian Kanoon's search headline: the words that matched, shown as such (not what the court held)
            snippet = " ".join(str(case.get("snippet") or "").split())
            link["snippet"] = snippet if len(snippet) <= MAX_SNIPPET_CHARS else \
                snippet[:MAX_SNIPPET_CHARS].rsplit(" ", 1)[0] + " …"
            links.append(link)
    return links


def build_sources_list(documents: List[Dict], law_found: bool = True, act_in_library: bool = False) -> List[str]:
    """
    Sources the answer was grounded on: each corpus document given to the analysis
    (deduplicated, in prompt order). Case law is listed separately (`case_law_links`).
    """
    sources: List[str] = []
    for doc in documents:
        label = source_label(doc.get("metadata") or {})
        if label not in sources:
            sources.append(label)
    sources = sources[:MAX_SOURCES]
    if not sources and not law_found:
        sources.append("No matching provision found by the search" if act_in_library else "No matching provision in the library")
    elif not sources:
        sources.append("General legal knowledge — verify from official sources")
    return sources


def _corpus() -> List[Dict]:
    """Every indexed chunk, for the citation cards (a section's notes can sit in any of its chunks)."""
    try:
        from backend.rag.hybrid_search import hybrid_rag
        return hybrid_rag.corpus_docs()
    except Exception as e:          # cards then read the chunk given to the analysis only
        logger.warning(f"Corpus not available for citation cards: {type(e).__name__}")
        return []


@traceable(name="Verification Agent")
def verification_agent(state: NyayMitraState) -> dict:
    final_response = state.get("final_response", "")
    research_results = state.get("research_results", [])
    kanoon_cases = state.get("kanoon_cases", [])
    draft_document = state.get("draft_document", "")
    language = state.get("language", "en")

    # Calculate confidence
    confidence = calculate_confidence(
        research_results, kanoon_cases, final_response, state.get("law_match", "")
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

    # A changed draft comes from the earlier draft, not from a legal search
    revision_only = (state.get("requested_actions") or []) == ["revise_draft"]
    if revision_only and not hallucination_detected:
        confidence = 1.0

    # Build sources
    # Name the documents the analysis was actually given (not just "the corpus")
    documents = context_documents(state)
    sources = build_sources_list(documents, state.get("law_match") != "none",
                                 bool(state.get("library_acts"))) if documents or not revision_only else []
    if revision_only:
        sources.insert(0, "इस बातचीत का पिछला मसौदा" if language == "hi" else "Earlier draft of this chat")
    kanoon_status = (state.get("source_status") or {}).get("indian_kanoon")
    if kanoon_status and kanoon_status != "ok":
        reason = {
            "not_configured": "not configured",
            "auth_failed": "refused the request (check the API token and account balance)",
            "unavailable": "temporarily unavailable",
            "error": "returned an error",
            "skipped": "not run (no search terms for this question)",
        }.get(kanoon_status, kanoon_status)
        sources.append(f"Case-law search (Indian Kanoon) {reason} — no case law was searched for this answer")

    # Add disclaimer
    disclaimer_hi = "\n\n⚠️ अस्वीकरण: यह जानकारी सामान्य कानूनी मार्गदर्शन के लिए है। न्यायालय में उद्धृत करने से पहले आधिकारिक स्रोतों से सत्यापित करें।"
    disclaimer_en = "\n\n⚠️ Disclaimer: This information is for general legal guidance only. Verify from official sources before citing in court. Consult a qualified lawyer for specific advice."

    enhanced_response = final_response + (disclaimer_hi if language == "hi" else disclaimer_en)

    # Guardian's urgent alert goes first so it can't be missed. The guardian runs before the
    # language is known, so its alert is English; a Hindi answer gets the Hindi alert
    # (answer eval 2026-12-06: Hindi questions got an English block on top).
    urgent_alert = state.get("urgent_alert", "")
    localized_alert = None
    if urgent_alert and language == "hi" and state.get("emergency_type"):
        localized_alert = urgent_alert = build_lawyer_alert(
            state["emergency_type"], state.get("urgency_level", ""), language="hi")
    if urgent_alert:
        enhanced_response = urgent_alert + "\n\n" + enhanced_response

    # Add sources
    if sources:
        sources_text = "\n\n📚 Sources:\n" + "\n".join(f"• {s}" for s in sources)
        enhanced_response += sources_text

    human_approval_needed = (
        # "I found no law on this" leaves nothing for a reviewer to approve
        (confidence < CONFIDENCE_THRESHOLD and state.get("law_match") != "none") or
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
        # one card per corpus source (Act, section, title, status notes, text version, opening words)
        source_details=source_details(documents, MAX_SOURCES, _corpus()) if documents else [],
        final_response=enhanced_response,
        urgent_alert=localized_alert,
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