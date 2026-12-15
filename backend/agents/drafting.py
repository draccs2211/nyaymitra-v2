"""
Drafting Agent - NyayMitra 2.0
1. LLM extracts document type + stated facts (never guessed; missing -> placeholder)
2. LLM drafts English + Hindi using the reviewed template (templates MCP server,
   data/templates/document_templates.json) as format reference,
   citing only provisions present in the research context
3. Citation guard flags provisions not found in that context
Falls back to deterministic template filling if the LLM fails.

When the message asks to change the draft of this chat ("revise_draft"), that draft is rewritten instead
(`revise_draft`): until 2026-12-15 a new one was generated from scratch and the asked changes were lost.
"""
from backend.state import NyayMitraState, initial_state
from backend.llm import Usage, chat_json
from backend.agents.facts import format_facts
from backend.agents.schemas import (
    DraftFields, DraftingOutput, DraftLLMOutput, RevisionLLMOutput, RevisionOutput, to_state,
)
from backend.mcp_client import MCPCallError, call_tool, run_sync
from backend.templates import get_template as load_template
from backend.utils.citations import (cited_numbers, find_case_names, find_unverified_acts,  # noqa: F401
                                     find_unverified_citations, research_context)
from langsmith import traceable
import logging

logger = logging.getLogger("nyaymitra.drafting")
from openai import OpenAI
from datetime import datetime
import json


def fetch_template(doc_type: str):
    """Reviewed template {english, hindi} via the templates MCP server; if the server
    call fails, read the same file directly. None if there is no template for doc_type."""
    try:
        data = run_sync(call_tool("templates", "get_template", {"doc_type": doc_type, "language": "both"}))
    except MCPCallError as e:
        logger.warning(f"templates MCP unavailable, reading file directly: {e}")
        return load_template(doc_type)
    if data.get("status") != "success":
        return None
    return {"english": data["template_english"], "hindi": data["template_hindi"]}


PLACEHOLDERS = {
    "sender_name": "[Client Name]",
    "sender_address": "[Client Address]",
    "sender_phone": "[Client Phone]",
    "recipient_name": "[Opposite Party Name]",
    "recipient_address": "[Opposite Party Address]",
    "subject": "[Subject]",
    "facts": "[Describe the facts of the case in detail]",
    "relief": "[State what action you want them to take]",
    "days": "15",
    "applicant_name": "[Applicant Name]",
    "applicant_address": "[Applicant Address]",
    "applicant_phone": "[Applicant Phone]",
    "department_name": "[Department Name]",
    "department_address": "[Department Address]",
    "information_requested": "[Describe the specific information you need]",
    "complainant_name": "[Complainant Name]",
    "complainant_address": "[Complainant Address]",
    "complainant_phone": "[Complainant Phone]",
    "opposite_party": "[Opposite Party Name]",
    "opposite_address": "[Opposite Party Address]",
    "complaint_details": "[Describe your complaint in detail]",
    "relief_sought": "[State what relief you are seeking]",
    "forum_name": "[Consumer Forum Name]",
    "forum_address": "[Forum Address]",
    "police_station": "[Police Station Name]",
    "incident_date": "[Date of Incident]",
    "incident_location": "[Location of Incident]",
    "incident_details": "[Describe the incident in detail]",
    "accused_name": "[Name of Accused if known]",
    "court_name": "[Court Name]",
    "client_name": "[Client Name]",
    "client_address": "[Client Address]",
    "lawyer_name": "[Advocate Name]",
    "lawyer_enrollment": "[Enrollment Number]",
    "case_details": "[Case Title and Number]",
}

# template placeholder -> DraftFields attribute (fallback filling)
FIELD_MAP = {
    "sender_name": "client_name", "sender_address": "client_address", "sender_phone": "client_phone",
    "applicant_name": "client_name", "applicant_address": "client_address", "applicant_phone": "client_phone",
    "complainant_name": "client_name", "complainant_address": "client_address", "complainant_phone": "client_phone",
    "client_name": "client_name", "client_address": "client_address",
    "recipient_name": "opposite_party_name", "recipient_address": "opposite_party_address",
    "opposite_party": "opposite_party_name", "opposite_address": "opposite_party_address",
    "accused_name": "opposite_party_name",
    "department_name": "authority_name", "department_address": "authority_address",
    "forum_name": "authority_name", "forum_address": "authority_address",
    "police_station": "authority_name", "court_name": "authority_name",
    "subject": "subject", "case_details": "subject",
    "facts": "facts", "information_requested": "facts", "complaint_details": "facts",
    "incident_details": "facts",
    "relief": "relief_sought", "relief_sought": "relief_sought",
    "incident_date": "incident_date", "incident_location": "incident_location",
}

# Facts a lawyer must supply before the document can be sent
REQUIRED_FIELDS = {
    "legal_notice": ["client_name", "client_address", "opposite_party_name",
                     "opposite_party_address", "facts", "relief_sought"],
    "rti_application": ["client_name", "client_address", "authority_name", "facts"],
    "consumer_complaint": ["client_name", "client_address", "opposite_party_name",
                           "opposite_party_address", "authority_name", "facts", "relief_sought"],
    "police_complaint": ["client_name", "client_address", "authority_name",
                         "incident_date", "incident_location", "facts"],
    "vakalatnama": ["client_name", "client_address", "authority_name", "subject"],
    "other": ["client_name", "facts"],
}

EXTRACTION_PROMPT = """You extract facts for drafting an Indian legal document.

Return JSON with exactly these keys:
{
  "document_type": "<one of: legal_notice, rti_application, consumer_complaint, police_complaint, vakalatnama, other>",
  "document_title": "<short title if document_type is other, else empty>",
  "client_name": null, "client_address": null, "client_phone": null,
  "opposite_party_name": null, "opposite_party_address": null,
  "authority_name": "<police station / public authority / consumer forum / court, if stated>",
  "authority_address": null,
  "subject": null, "facts": "<facts stated by the user, in neutral third person>",
  "relief_sought": null, "amount": null, "incident_date": null, "incident_location": null
}

Rules:
- Use ONLY information explicitly present in the query, the known facts or the conversation. If a value is not stated, use null.
- NEVER invent names, addresses, phone numbers, dates, amounts or authorities.
- Pick document_type from what the user asks to draft; use "other" (with document_title) if none fits.
Return ONLY JSON."""

DRAFTING_PROMPT = """You are drafting an Indian legal document for review by a lawyer.

Return JSON: {"english": "<full document in formal English>", "hindi": "<the same document in formal Hindi (Devanagari)>"}

Rules:
- Follow the structure of the FORMAT REFERENCE when one is given.
- Use only the facts in EXTRACTED FIELDS. Where a field is null, keep a bracketed placeholder such as [Client Name] - never invent it.
- Keep EVERY line of the format reference (addresses, phone, signature, etc.). Never drop a line because its value is unknown - write the placeholder, e.g. [Opposite Party Address], [Client Phone].
- Cite statutory provisions ONLY if they appear in ALLOWED LEGAL CONTEXT. If none fit, cite none. Never cite case law.
- Do not state conclusions about case strength or likely outcome.
- Use today's date given below.
Return ONLY JSON."""

REVISION_PROMPT = """You revise an existing draft of an Indian legal document for a lawyer.

You receive the current draft in English and Hindi, the change the lawyer asks for, and the known facts.
Return JSON:
{"english": "<the whole revised document in formal English>",
 "hindi": "<the same revised document in formal Hindi (Devanagari)>",
 "changes": ["<one change you made>"],
 "not_done": ["<a requested change you did not make, and why>"]}

Rules:
- Make every change asked for, in BOTH languages, and nothing else. Keep all other wording, paragraphs, line
  breaks, names, dates, amounts and bracketed placeholders such as [Client Address] exactly as they are.
- A change that affects several places is made in all of them (a new deadline also where it is repeated).
- Take the request part by part. Each part ends up either in the document and in "changes", or in "not_done".
- "Firmer" means rewriting the demand and the sentence about what follows if it is not met in more insistent
  words ("You are hereby finally called upon to ..."); "softer" the opposite. The facts stay as they are.
- If the request is about another kind of document than this draft (it speaks of a notice and this is a plaint),
  return the draft unchanged and say so in not_done.
- If the request is only about one language or about simpler wording, still return both texts in full.
  Documents exist in English and Hindi only: any other language goes to not_done.
- Use only facts from the current draft, the request and the known facts. Never invent names, dates, amounts or
  addresses: write a bracketed placeholder instead.
- Cite statutory provisions ONLY if they are already in the draft or in ALLOWED LEGAL CONTEXT. If the request
  names a provision listed under NOT FOUND, leave it out and say so in not_done. Never cite case law.
- Never add a threat of violence or of anything unlawful, a false statement or a false date: put it in not_done.
- "changes" and "not_done" are short sentences in the language named under "Note language". List only what you
  really did.
Return ONLY JSON."""

# Longer drafts cannot be rewritten in one reply: the lawyer edits them in the draft panel
MAX_REVISION_CHARS = 16_000

REVISION_TEXTS = {
    "en": {"updated": "Draft updated", "where": "The whole revised document is in the draft panel, in English and Hindi. "
                                                "If the earlier version was sent for review, it is still in the queue as it was.",
           "changes": "What changed", "not_done": "Not changed",
           "same": "The draft was not changed.",
           "failed": "I could not change the draft right now, so it is as it was. Try again, or edit the text in the draft panel.",
           "too_long": "This draft is too long for me to rewrite in one go, so it is as it was. Please edit the text in the draft panel."},
    "hi": {"updated": "मसौदा बदल दिया गया", "where": "पूरा संशोधित दस्तावेज़ मसौदा पैनल में अंग्रेज़ी और हिंदी में है। "
                                                    "पहले वाला संस्करण समीक्षा के लिए भेजा गया था तो वह सूची में वैसा ही है।",
           "changes": "क्या बदला", "not_done": "क्या नहीं बदला",
           "same": "मसौदे में कोई बदलाव नहीं हुआ।",
           "failed": "अभी मसौदा नहीं बदला जा सका, वह पहले जैसा ही है। फिर प्रयास करें, या मसौदा पैनल में पाठ स्वयं बदलें।",
           "too_long": "यह मसौदा एक बार में दोबारा लिखने के लिए बहुत लंबा है, इसलिए वह पहले जैसा ही है। कृपया मसौदा पैनल में पाठ स्वयं बदलें।"},
}


def _today() -> str:
    return datetime.now().strftime("%d/%m/%Y")


def fill_template(template: str, values: dict) -> str:
    result = template
    for key, value in values.items():
        result = result.replace(f"{{{key}}}", str(value))
    return result


def _allowed_context(state: NyayMitraState, tmpl) -> str:
    parts = [research_context(state)]
    if tmpl:  # curated templates may cite their own enabling provision (e.g. RTI s.6(1))
        parts += [tmpl["english"], tmpl["hindi"]]
    return "\n".join(p for p in parts if p)


def _llm_json(system: str, user: str, max_tokens: int):
    """Returns (dict, Usage)."""
    return chat_json(OpenAI, system, user, max_tokens=max_tokens, temperature=0.2)


def extract_fields(state: NyayMitraState) -> DraftFields:
    history = state.get("conversation_history", [])[-4:]
    convo = "\n".join(f"{m['role'].upper()}: {m['content'][:300]}" for m in history)
    user = f"Query: {state.get('user_query', '')}\n"
    facts_block = format_facts(state.get("case_facts") or {})
    if facts_block:
        user += f"\n{facts_block}\n"
    if convo:
        user += f"\nRecent conversation:\n{convo}\n"
    data, usage = _llm_json(EXTRACTION_PROMPT, user, 700)
    return DraftFields.model_validate(data), usage


def missing_fields(fields: DraftFields) -> list:
    return [f for f in REQUIRED_FIELDS.get(fields.document_type, []) if getattr(fields, f) is None]


def template_fallback(fields: DraftFields, tmpl) -> tuple:
    """Deterministic fill of the reviewed template with whatever was extracted."""
    values = dict(PLACEHOLDERS, date=_today())
    for key, attr in FIELD_MAP.items():
        val = getattr(fields, attr)
        if val is not None:
            values[key] = val
    if tmpl is None:  # "other": no reviewed template - minimal skeleton
        title = fields.document_title or "[Document Title]"
        body = (f"{title.upper()}\n\nDate: {values['date']}\n\n"
                f"{values['facts']}\n\nRelief sought: {values['relief_sought']}\n\n"
                f"{values['client_name']}\n{values['client_address']}")
        return body, body
    return fill_template(tmpl["english"], values), fill_template(tmpl["hindi"], values)


def wants_revision(state: NyayMitraState) -> bool:
    draft = state.get("previous_draft") or {}
    return "revise_draft" in (state.get("requested_actions") or []) and bool(draft.get("english") or draft.get("hindi"))


def still_missing(fields: list, text: str) -> list:
    """Of the facts missing from the earlier draft, those whose placeholder is still in the text."""
    def open_blank(field: str) -> bool:
        return any(PLACEHOLDERS[key] in text for key, attr in FIELD_MAP.items() if attr == field)
    return [f for f in fields if open_blank(f)]


def _note(t: dict, *blocks) -> str:
    return "\n\n".join(f"**{t[h]}**\n" + (body if isinstance(body, str) else "\n".join(f"- {x}" for x in body))
                       for h, body in blocks if body)


def revise_draft(state: NyayMitraState) -> dict:
    """The chat's latest draft with the asked changes. If that fails, the draft stays as it was and the note says so."""
    t = REVISION_TEXTS["hi" if state.get("language") == "hi" else "en"]
    old = state.get("previous_draft") or {}
    old_en, old_hi = old.get("english") or "", old.get("hindi") or ""
    # With a legal question in the same message its answer stays, the note about the draft goes below it
    answer = (state.get("case_analysis") or {}).get("analysis", "")

    def reply(note: str, **fields) -> dict:
        return to_state(RevisionOutput(final_response=f"{answer}\n\n{note}" if answer else note, **fields))

    if len(old_en) + len(old_hi) > MAX_REVISION_CHARS:
        return reply(t["too_long"])

    # A provision named in the request: its text from the corpus, if research has not fetched it already
    found, unresolved = state.get("cited_sections") or [], state.get("unresolved_provisions") or []
    if state.get("cited_provisions") and not found and not unresolved:
        from backend.rag.hybrid_search import hybrid_rag
        from backend.rag.provisions import lookup_cited
        found, unresolved = lookup_cited(state["cited_provisions"], hybrid_rag.corpus_docs())
    context = research_context({**state, "cited_sections": found})
    user = (
        f"Today's date: {_today()}\nNote language: {'Hindi (Devanagari)' if t is REVISION_TEXTS['hi'] else 'English'}\n\n"
        f"CHANGE ASKED FOR:\n{state.get('user_query', '')}\n\n"
        f"CURRENT DRAFT (English):\n{old_en or '(none)'}\n\nCURRENT DRAFT (Hindi):\n{old_hi or '(none)'}\n\n"
        f"{format_facts(state.get('case_facts') or {})}\n\n"
        f"ALLOWED LEGAL CONTEXT:\n{context[:4000] or '(none)'}\n\n"
        f"NOT FOUND (not in the library, do not cite): {'; '.join(unresolved) or 'none'}"
    )
    try:
        data, usage = _llm_json(REVISION_PROMPT, user, 6000)
        new = RevisionLLMOutput.model_validate(data)
    except Exception as e:
        logger.warning("Draft revision failed: %s", type(e).__name__)
        return reply(t["failed"])

    if (new.english.split(), new.hindi.split()) == (old_en.split(), old_hi.split()):
        return reply("\n\n".join(x for x in (t["same"], _note(t, ("not_done", new.not_done))) if x), tokens_used=usage.total)

    allowed = "\n".join([old_en, old_hi, context])
    unverified = (find_unverified_citations([new.english, new.hindi], allowed)
                  + find_unverified_acts([new.english, new.hindi], allowed)
                  + find_case_names([new.english, new.hindi]))
    logger.info("Draft revised: %d change(s), %d not done, unverified=%s",
                len(new.changes), len(new.not_done), unverified)
    return reply(
        _note(t, ("updated", t["where"]), ("changes", new.changes), ("not_done", new.not_done)),
        draft_document=new.hindi if state.get("language") == "hi" else new.english,
        document_type=old.get("document_type") or "other",
        document_english=new.english, document_hindi=new.hindi,
        draft_missing_fields=still_missing(old.get("missing_fields") or [], new.english),
        # flagged in the earlier draft and still there: stays flagged
        draft_unverified_citations=unverified + [u for u in old.get("unverified") or []
                                                 if u.split(": ", 1)[-1] in new.english + new.hindi and u not in unverified],
        draft_method="llm_revision",
        cited_sections=found or None, unresolved_provisions=unresolved or None,
        tokens_used=usage.total,
    )


@traceable(name="Drafting Agent")
def drafting_agent(state: NyayMitraState) -> dict:
    if wants_revision(state):
        return revise_draft(state)
    language = state.get("language", "en")

    # 1. Field extraction (LLM). On failure we still draft a placeholder template.
    usage = Usage()
    try:
        fields, u = extract_fields(state)
        usage += u
    except Exception as e:
        logger.warning(f"Extraction failed: {e}")
        fields = DraftFields()

    doc_type = fields.document_type
    tmpl = fetch_template(doc_type)
    allowed = _allowed_context(state, tmpl)

    # 2. Drafting (LLM)
    method = "llm"
    try:
        analysis = (state.get("case_analysis") or {}).get("analysis", "")[:1500]
        title = f" ({fields.document_title})" if fields.document_title else ""
        user = (
            f"Today's date: {_today()}\n"
            f"Document type: {doc_type}{title}\n\n"
            f"EXTRACTED FIELDS:\n{fields.model_dump_json(indent=1)}\n\n"
            f"FORMAT REFERENCE:\n{tmpl['english'] if tmpl else '(none - use standard Indian format)'}\n\n"
            f"ALLOWED LEGAL CONTEXT:\n{allowed[:4000] or '(none)'}\n\n"
            f"LEGAL ANALYSIS (for context, do not copy conclusions):\n{analysis or '(none)'}"
        )
        data, u = _llm_json(DRAFTING_PROMPT, user, 3500)
        usage += u
        draft = DraftLLMOutput.model_validate(data)
        doc_english, doc_hindi = draft.english, draft.hindi
    except Exception as e:
        logger.warning(f"LLM drafting failed, using template: {e}")
        method = "template_fallback"
        doc_english, doc_hindi = template_fallback(fields, tmpl)

    unverified = (find_unverified_citations([doc_english, doc_hindi], allowed)
                  + find_unverified_acts([doc_english, doc_hindi], allowed)
                  + find_case_names([doc_english, doc_hindi]))
    missing = missing_fields(fields)
    draft_doc = doc_hindi if language == "hi" else doc_english

    logger.info(f"Draft: type={doc_type} method={method} missing={missing} unverified={unverified}")

    return to_state(DraftingOutput(
        draft_document=draft_doc,
        document_type=doc_type,
        document_hindi=doc_hindi,
        document_english=doc_english,
        draft_missing_fields=missing,
        draft_unverified_citations=unverified,
        draft_method=method,
        tokens_used=usage.total,
    ))


# ── Test ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    test_cases = [
        {
            "query": "Draft legal notice to landlord for not returning security deposit of Rs 50000",
            "domain": "property",
            "language": "en"
        },
        {
            "query": "Need RTI application for PM Awas Yojana status",
            "domain": "rti",
            "language": "en"
        },
        {
            "query": "Consumer forum complaint for defective washing machine",
            "domain": "consumer",
            "language": "en"
        },
        {
            "query": "Police complaint against neighbor for threatening",
            "domain": "criminal",
            "language": "en"
        },
        {
            "query": "मकान मालिक को कानूनी नोटिस भेजना है",
            "domain": "property",
            "language": "hi"
        },
    ]

    base_state = initial_state()

    print("=" * 60)
    print("DRAFTING AGENT TEST")
    print("=" * 60)

    for tc in test_cases:
        base_state["user_query"] = tc["query"]
        base_state["legal_domain"] = tc["domain"]
        base_state["language"] = tc["language"]

        result = drafting_agent(base_state)

        print(f"\nQuery  : {tc['query'][:50]}")
        print(f"Doc type: {result['document_type']}")
        print(f"\nDocument preview:")
        doc = result["document_hindi"] if tc["language"] == "hi" else result["document_english"]
        print(doc[:400])
        print("=" * 60)