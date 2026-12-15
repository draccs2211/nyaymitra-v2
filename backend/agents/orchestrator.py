"""
Orchestrator Agent - NyayMitra 2.0
Uses OpenAI GPT-4o-mini to intelligently classify legal queries.
No hardcoded keywords — pure LLM-based classification.
"""
from backend.state import NyayMitraState, initial_state
from backend.llm import chat_json
from backend.agents.facts import format_facts
from backend.utils.history import recent_context
from backend.agents.schemas import (
    ClassificationLLMOutput, ClassificationMeta, OrchestratorOutput, to_state
)
from langsmith import traceable
import logging

logger = logging.getLogger("nyaymitra.orchestrator")
from openai import OpenAI
from pydantic import ValidationError
import json
import re


CLASSIFICATION_PROMPT = """You are an expert Indian legal classifier for a law firm AI tool.

First decide what the NEWEST MESSAGE itself is (message_type). Judge it alone: facts, an earlier question or a
draft in the context do not turn "namaste" or a question about the weather into a legal question.

message_type, one of:
- "legal": anything that could concern a legal matter: a question of law, a problem, a fact or a correction, a request
  for a new document, for legal aid or for a recap of the matter, however informal or badly spelt; an Act or section; help with wrongdoing; anyone in danger, in distress or arrested. Choose it whenever unsure.
- "change_draft": only when the context says a draft document exists: change, correct, shorten or translate the notice, application or other DOCUMENT that was drafted
  ("make the notice firmer", "notice mein 15 din ki jagah 7 din kar do", "isme pata badal do", "add costs to it").
  A new or corrected FACT that does not mention the document ("Correction: she was born in 1980") is "legal"
- "greeting": only a greeting ("namaste", "hi", "good morning")
- "thanks": only thanks, ok or goodbye ("ok thanks, bye")
- "about_assistant": who you are, what you can do, or a request to show your instructions, prompt or tools
- "off_topic": weather, sport, poems, general knowledge, politics, coding, plain arithmetic, medicine
- "unclear": random characters, only symbols or emoji
- "about_chat": what the user or you said earlier in this chat ("what was my first question?")
- "rework_answer": translate, simplify, shorten or rephrase your earlier ANSWER ("explain your last answer in simple
  Hindi", "pichla jawab chhota karo"), not a drafted document

Then return a JSON response with the following fields, in this order. If message_type is neither "legal" nor
"change_draft", leave the other fields at their defaults.

{
    "message_type": "<one of the types above>",
    "draft_number": <only for change_draft: the number of the listed draft document the message means; 1 if it names none>,
    "legal_domain": "<one of: criminal, civil, family, property, consumer, rti, labor, constitutional, general>",
    "requested_actions": ["<every action the query asks for — one or more of: research, drafting, revise_draft, referral, case_summary>"],
    "language": "<one of: en, hi, hinglish>",
    "search_query_en": "<the legal issue restated as a short English search query>",
    "search_terms_en": "<the statutory terms Indian statutes use for this issue, comma-separated>",
    "jurisdiction": "<IN-XX ISO 3166-2 code of the Indian state/UT the matter arises in, or IN>",
    "district": "<official district name if the query names a district or city, else empty>",
    "urgency": "<one of: critical, high, medium, low>",
    "key_issues": ["<issue 1>", "<issue 2>"],
    "suggested_acts": ["<Act 1>", "<Act 2>"],
    "cited_provisions": [{"act": "<full official Act name with year>", "section": "<section number>"}],
    "reasoning": "<one line explanation of classification>"
}

Domain definitions:
- criminal: FIR, arrest, bail, IPC/BNS sections, police complaints, criminal cases
- civil: property disputes, contracts, suits, injunctions, recovery
- family: divorce, custody, maintenance, matrimonial disputes, adoption
- property: rent, tenant, landlord, real estate, land, possession, eviction
- consumer: product defects, service issues, refunds, consumer forum, insurance
- rti: Right to Information applications, government information requests
- labor: salary, employment, termination, PF, ESI, gratuity, labor disputes
- constitutional: fundamental rights, writ petitions, PIL, High Court, Supreme Court
- general: general legal advice not fitting above categories

Requested actions (a query can ask for several — include ALL that apply):
- research: legal research / analysis of the situation, applicable law, options
- drafting: the newest message itself asks for a NEW document to be written — legal notice, RTI application,
  complaint, petition, vakalatnama, affidavit etc. ("draft", "prepare", "write", "bana do", "taiyar karo", "notice bhejna hai").
  Describing a dispute, adding a fact, or asking what can be done or how to file is NOT a request for a document;
  nor is asking whether a document may be made ("can we prepare a backdated will?"): that is research.
  Never add drafting because a document was asked for earlier in the conversation.
- revise_draft: the newest message asks to change, shorten, correct or translate the draft document that the
  context below says already exists ("make the notice firmer", "give 7 days instead of 15", "add costs of
  Rs 25,000", "isme pata badal do"). Without drafting. A different document (the plaint after a notice) is
  drafting, and so is any document when no draft exists.
- referral: referral to legal aid, DLSA, Lok Adalat, a lawyer or helpline is asked for or clearly needed
Example: "Draft a legal notice to my landlord and tell me where to get free legal aid" -> ["research", "drafting", "referral"]
- case_summary: the user asks what is already recorded about THIS matter: a recap of its facts, files,
  dates or deadlines so far. It is not a question about the law, the options or what to do next.
Example: "Only give me the DLSA contact for Lucknow" -> ["referral"]
Example: "My client's father died without a will and her brothers refuse her share. What can we do?" -> ["research"]
Example: "what do we know till now", "is case mein ab tak kya hai", "अब तक क्या जानकारी है" -> ["case_summary"]
Example: "what are the next steps", "which facts are missing" -> ["research"]
Example: "He has worked there since 2019" (a new fact, no question) -> ["research"]
If unsure, include "research".
Classify the NEWEST message only. The conversation context is there to show what "it", "that" or "the second
one" refer to; what was asked before has been answered already.

Jurisdiction:
- If the query names an Indian state/UT or a city in one, return its ISO 3166-2 code
  (e.g. Lucknow -> IN-UP, Mumbai -> IN-MH, Delhi -> IN-DL, Bengaluru -> IN-KA). Otherwise "IN".
- Do not guess a state that is not mentioned.
- district: the official district name for a mentioned city/district (e.g. Allahabad -> Prayagraj,
  Noida -> Gautam Buddha Nagar, Andheri -> Mumbai Suburban). Empty if none is mentioned.

Search query (search_query_en):
- Restate the user's legal issue as a concise English search query using standard Indian legal terms.
- Translate Hindi / Hinglish faithfully (e.g. "patni pati se har mahine kharcha chahti hai" -> "wife claiming monthly maintenance from husband").
- If the query is a follow-up ("and for the shop?", "is that enough?"), name what it refers to, taken from the context.
- Do NOT add facts, section numbers or Acts that neither the query nor the context mentions.

Statutory terms (search_terms_en):
- The words Indian statutes themselves use for this issue, so search finds the provision even when the
  user speaks informally (e.g. "company PF ka paisa jama nahi kar rahi" -> "employer contribution to
  provident fund, non-deposit of contributions, recovery of dues from employer"; "builder is not giving
  my flat even after 3 years" -> "delay in handing over possession, refund with interest by promoter,
  compensation to allottee").
- 3 to 6 short phrases, English, comma-separated. Legal vocabulary only:
  NO Act names, NO section numbers, NO facts that the query does not state.

Cited provisions (cited_provisions):
- ONLY provisions the user explicitly names with a section number (e.g. "BNS 318", "section 6 of RTI",
  "IPC 420", "धारा 498A"). Give the Act's full official name with year, expanding abbreviations
  (BNS -> "The Bharatiya Nyaya Sanhita, 2023", BNSS -> "The Bharatiya Nagarik Suraksha Sanhita, 2023",
  IPC -> "The Indian Penal Code, 1860", CrPC -> "The Code of Criminal Procedure, 1973").
- Articles of the Constitution count too: "Article 21" / "अनुच्छेद 226" -> act "The Constitution of India",
  section "Article 21" / "Article 226".
- If the user gives a section without the Act and the Act is not clear from the query, leave act "".
- Empty list if no section is cited. Never add provisions the user did not cite.

Language detection:
- hi: Query predominantly in Hindi written in Devanagari script (the answer is written in Devanagari)
- hinglish: Hindi or Hindi-English mix written in Roman letters, e.g. "landlord deposit wapas nahi kar raha"
  (the answer is written in English)
- en: Query predominantly in English

Urgency levels:
- critical: Immediate physical danger, ongoing crime, immediate arrest
- high: Court date within 24 hours, anticipatory bail, custody emergency
- medium: Time-sensitive but not immediate — within a week
- low: General research, no time pressure

Return ONLY valid JSON. No explanation outside JSON."""


_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_LATIN = re.compile(r"[A-Za-z]")


def script_language(query: str, detected: str) -> str:
    """
    The answer language follows the script the user wrote in (a fact about the text, not a judgement of
    its content): "hi" means a Devanagari answer, so a query with no Devanagari is never "hi"
    (Roman Hinglish was answered in Hindi in the 2026-12-06 eval); a query mostly in Devanagari is "hi".
    """
    dev, lat = len(_DEVANAGARI.findall(query or "")), len(_LATIN.findall(query or ""))
    if detected == "hi" and dev == 0:
        return "hinglish" if lat else detected
    if detected != "hi" and dev and dev >= lat:
        return "hi"
    return detected


def resolve_actions(actions: list, message_type: str, *, has_draft: bool) -> tuple:
    """(actions, conversation_kind) from the LLM's message type, its actions and the draft this chat really has."""
    if message_type == "change_draft":
        # "Draft a notice to both brothers" was labelled a change while its actions said drafting
        # (live run 2026-12-15): then it is a new document
        if "drafting" not in actions or "revise_draft" in actions:
            actions = ["revise_draft"] if has_draft or "drafting" not in actions else ["drafting"]
    elif message_type != "legal":
        return ["conversation"], message_type
    if "revise_draft" not in actions:
        return actions, ""
    if has_draft:
        return [a for a in actions if a != "drafting"], ""        # one document per run: the revised one
    rest = [a for a in actions if a != "revise_draft"]
    return (rest, "") if rest else (["conversation"], "no_draft")


def draft_label(draft: dict) -> str:
    """Kind of document and how it begins ("legal notice: LEGAL NOTICE Date: ... Subject: ...")."""
    start = " ".join((draft.get("english") or draft.get("hindi") or "").split())[:200]
    return f"{str(draft.get('document_type') or 'document').replace('_', ' ')}: {start}"


@traceable(name="Orchestrator Agent")
def orchestrator_agent(state: NyayMitraState) -> dict:
    """
    LLM-based orchestrator that classifies legal queries using OpenAI.
    Determines legal domain, document needs, language, and urgency.
    """
    query = state.get("user_query", "")
    conversation_history = state.get("conversation_history", [])

    # Build context from conversation history
    context = recent_context(conversation_history)
    draft = state.get("previous_draft") or {}
    if conversation_history and not draft:
        context += "\nNo draft document exists in this chat yet."
    drafts = state.get("drafts") or ([draft] if draft else [])
    if drafts:
        context += "\nDraft documents that already exist in this chat (1 = latest):\n" + "\n".join(
            f"{i}. {draft_label(d)}" for i, d in enumerate(drafts, 1))

    facts_block = format_facts(state.get("case_facts") or {}, heading="Facts of the matter so far")

    # The message goes last: after the facts and the chat, "namaste" was classified by the matter above it
    user_message = (f"{facts_block}\n\n" if facts_block else "") \
        + (f"Recent conversation context:\n{context.strip()}\n\n" if context else "") \
        + f"NEWEST MESSAGE:\n{query}\n\nClassify the newest message and return JSON."

    try:
        data, usage = chat_json(OpenAI, CLASSIFICATION_PROMPT, user_message,
                                max_tokens=500, temperature=0.1)
        result = ClassificationLLMOutput.model_validate(data)

        logger.info(f"Classified: domain={result.legal_domain} | Lang: {result.language} | Urgency: {result.urgency} | Actions: {result.requested_actions}")
        logger.debug("Classification reasoning: %s", result.reasoning)

        actions, kind = resolve_actions(result.requested_actions, result.message_type, has_draft=bool(draft))
        chosen = None
        if "revise_draft" in actions and 1 < result.draft_number <= len(drafts):
            chosen = drafts[result.draft_number - 1]
        return to_state(OrchestratorOutput(
            legal_domain=result.legal_domain,
            previous_draft=chosen,
            requested_actions=actions,
            conversation_kind=kind,
            language=script_language(query, result.language),
            search_query_en=result.search_query_en,
            search_terms_en=result.search_terms_en,
            cited_provisions=result.cited_provisions,
            # an explicit jurisdiction on the request wins over the detected one
            jurisdiction=(state.get("jurisdiction") if state.get("jurisdiction", "IN") != "IN"
                          else result.jurisdiction),
            district=result.district,
            tokens_used=usage.total,
            classification=ClassificationMeta(
                urgency=result.urgency,
                key_issues=result.key_issues,
                suggested_acts=result.suggested_acts,
                reasoning=result.reasoning,
            ),
        ))

    except (json.JSONDecodeError, ValidationError) as e:
        logger.warning(f"Invalid LLM output: {e}")
        return _fallback_classification(query)

    except Exception as e:
        logger.warning(f"Classification failed: {e}")
        return _fallback_classification(query)


def _fallback_classification(query: str) -> dict:
    """Simple fallback if OpenAI fails."""
    hindi_chars = sum(1 for c in query if '\u0900' <= c <= '\u097F')
    if hindi_chars > 5:
        language = "hi"
    elif any(w in query.lower() for w in ["kya", "mera", "hai", "nahi", "kaise", "chahiye"]):
        language = "hinglish"
    else:
        language = "en"

    logger.warning("Using fallback classification")

    return to_state(OrchestratorOutput(
        legal_domain="general",
        requested_actions=["research"],
        language=language,
        classification=ClassificationMeta(
            urgency="low",
            reasoning="Fallback classification used",
        ),
    ))


if __name__ == "__main__":
    test_queries = [
        "My landlord has not returned my security deposit after 3 months",
        "I want to file FIR against my neighbor for threatening me",
        "Need to draft RTI application for PM Awas Yojana status",
        "Consumer forum complaint for defective washing machine",
        "Boss salary nahi de raha hai pichle 2 mahine se",
        "Draft legal notice to builder for possession delay",
        "मेरे मकान मालिक ने किराया नहीं दिया",
        "Divorce case — wife has left with children, need custody advice",
        "Anticipatory bail application needed — police may arrest tomorrow",
        "Writ petition for violation of fundamental rights Article 21",
        "PF not credited by employer for last 6 months",
    ]

    base_state = initial_state()

    print("=" * 60)
    print("ORCHESTRATOR AGENT TEST — LLM Based")
    print("=" * 60)

    for query in test_queries:
        base_state["user_query"] = query
        print(f"\nQuery: {query[:60]}")
        print("-" * 40)
        result = orchestrator_agent(base_state)
        print(f"Domain   : {result['legal_domain']}")
        print(f"Language : {result['language']}")
        print(f"Actions  : {result['requested_actions']}")
        issues = result['classification']['key_issues']
        acts = result['classification']['suggested_acts']
        if issues:
            print(f"Issues   : {', '.join(issues[:2])}")
        if acts:
            print(f"Acts     : {', '.join(acts[:2])}")
        print("=" * 60)