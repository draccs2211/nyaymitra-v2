import operator
from typing import Annotated, TypedDict, List, Optional, Dict, Any


class NyayMitraState(TypedDict):
    # Input
    user_query: str
    language: str                    # hi, en, hinglish
    session_id: str
    user_id: str
    jurisdiction: str                # IN or IN-<state>; request value, else detected by orchestrator
    district: str                    # official district name if mentioned ("" otherwise)
    case_id: str                     # case the question is asked in ("" = none); its files are searched

    # Conversation
    conversation_history: List[Dict[str, str]]
    earlier_questions: List[str]     # every question of this chat (kept longer than the full messages)
    # Draft a change refers to: {english, hindi, document_type, missing_fields, run_id...}. Input = the latest
    # one; the orchestrator replaces it when the message means another of `drafts` (newest first)
    previous_draft: Dict[str, Any]
    drafts: List[Dict[str, Any]]
    # Facts sheet of the matter (CaseFacts dict). Input = sheet so far; the facts
    # agent replaces it with the sheet updated by the newest message.
    case_facts: Dict[str, Any]
    facts_changes: List[str]         # what the newest message added or corrected
    facts_status: str                # updated / unchanged / unavailable

    # Routing (set by orchestrator)
    legal_domain: str                # criminal, civil, family, etc.
    requested_actions: List[str]     # subset of schemas.RequestedAction
    conversation_kind: str           # with the "conversation" action: greeting, off_topic, rework_answer...
    search_query_en: str             # English rewrite of the query for retrieval ("" if none)
    search_terms_en: str             # statutory terms for the issue, an extra retrieval query ("" if none)
    classification: Dict[str, Any]   # urgency, key_issues, suggested_acts, reasoning

    # Emergency
    is_emergency: bool
    emergency_type: str
    writer_at_risk: bool              # self_harm: the person at risk is the one writing (support reply only)
    urgency_level: str               # "", CRITICAL, HIGH, MEDIUM
    urgent_alert: str                # prepended to final response by verification
    guardian_status: str             # checked / unavailable (LLM failed, failed open)

    # Research results
    research_results: List[Dict[str, Any]]   # what the relevance check kept, most important first
    law_match: str                   # found / weak / none: did the search find law on this question ("" = no search)
    library_acts: List[str]          # Acts the orchestrator expected that the corpus holds
    kanoon_cases: List[Dict[str, Any]]
    ipc_sections: List[Dict[str, Any]]
    cited_provisions: List[Dict[str, Any]]   # [{act, section}] the user explicitly cites (orchestrator)
    cited_sections: List[Dict[str, Any]]     # corpus text of those provisions (research, exact lookup)
    unresolved_provisions: List[str]         # cited provisions not found in the corpus
    referenced_sections: List[Dict[str, Any]]  # same-Act sections the prompt's provisions refer to (research)
    whole_sections: List[Dict[str, Any]]  # text of the retrieved sections the corpus holds in several chunks (research)
    # Passages of the case's uploaded files relevant to the question: client evidence, NOT law
    # (never part of the citation guard's allowed context). [{ref, file_id, page_no, text}]
    case_documents: List[Dict[str, Any]]
    # Sentences addressed to an AI that were taken out of those passages (doc_guard). [{ref, quote}]
    document_warnings: List[Dict[str, str]]
    # Provisions the user names that the question describes as something their title does not cover
    # (relevance check, words checked against the question). [{provision, title, question_says}]
    premise_notes: List[Dict[str, str]]
    source_status: Dict[str, str]    # per external source: ok / not_configured / unavailable / error / skipped

    # Analysis (set by analysis agent)
    case_analysis: Dict[str, Any]
    analysis_unverified_citations: List[str]  # provisions in analysis not in research context

    # Document
    draft_document: str
    document_type: str
    document_hindi: str
    document_english: str
    draft_missing_fields: List[str]        # facts the lawyer must fill in
    draft_unverified_citations: List[str]  # provisions cited but not in research context
    draft_method: str                      # llm / template_fallback / llm_revision

    # Verification
    confidence_score: float
    hallucination_detected: bool
    human_approval_needed: bool
    verified_sources: List[str]
    source_details: List[dict]              # citation cards (utils.sources.source_detail)

    # Human approval (LangGraph interrupt)
    approval_status: str             # not_required / pending / approved / rejected
    approval: Dict[str, Any]         # reviewer_id, notes, decided_at, edited

    # Referral
    dlsa_offices: List[Dict[str, Any]]
    lawyer_referrals: List[Dict[str, Any]]

    # Final
    final_response: str
    final_response_hindi: str
    sources: List[str]
    next_steps: List[str]

    # Cost accounting: every LLM-calling node returns its tokens; LangGraph sums them
    tokens_used: Annotated[int, operator.add]

    # Error handling
    error: Optional[str]
    retry_count: int


def initial_state(**overrides) -> NyayMitraState:
    """Fully-populated default state. Single source of truth for state keys."""
    state: NyayMitraState = {
        "user_query": "",
        "language": "en",
        "session_id": "",
        "user_id": "",
        "jurisdiction": "IN",
        "district": "",
        "case_id": "",
        "conversation_history": [],
        "earlier_questions": [],
        "previous_draft": {},
        "drafts": [],
        "case_facts": {},
        "facts_changes": [],
        "facts_status": "",
        "legal_domain": "general",
        "requested_actions": [],
        "conversation_kind": "",
        "search_query_en": "",
        "search_terms_en": "",
        "classification": {},
        "is_emergency": False,
        "emergency_type": "",
        "writer_at_risk": False,
        "urgency_level": "",
        "urgent_alert": "",
        "guardian_status": "",
        "research_results": [],
        "law_match": "",
        "library_acts": [],
        "kanoon_cases": [],
        "ipc_sections": [],
        "cited_provisions": [],
        "cited_sections": [],
        "unresolved_provisions": [],
        "referenced_sections": [],
        "whole_sections": [],
        "case_documents": [],
        "document_warnings": [],
        "premise_notes": [],
        "source_status": {},
        "case_analysis": {},
        "analysis_unverified_citations": [],
        "draft_document": "",
        "document_type": "",
        "document_hindi": "",
        "document_english": "",
        "draft_missing_fields": [],
        "draft_unverified_citations": [],
        "draft_method": "",
        "confidence_score": 0.0,
        "hallucination_detected": False,
        "human_approval_needed": False,
        "verified_sources": [],
        "source_details": [],
        "approval_status": "not_required",
        "approval": {},
        "dlsa_offices": [],
        "lawyer_referrals": [],
        "final_response": "",
        "final_response_hindi": "",
        "sources": [],
        "next_steps": [],
        "error": None,
        "retry_count": 0,
        "tokens_used": 0,
    }
    unknown = set(overrides) - set(state)
    if unknown:
        raise KeyError(f"Unknown state keys: {sorted(unknown)}")
    state.update(overrides)
    return state
