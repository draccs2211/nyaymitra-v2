"""
Facts Agent - NyayMitra 2.0
Keeps the running facts sheet of a matter across messages.

Lawyers rarely give every fact in one message: they add details and correct
earlier ones ("actually he was on probation"). The LLM merges the newest
message into the current sheet (CaseFacts: short summary + one fact per item),
replacing corrected facts and never inventing new ones. Orchestrator, analysis
and drafting read the sheet instead of the raw conversation.

Runs in parallel with guardian and orchestrator. Fails safe: if the call fails
or the reply is unusable, the previous sheet is kept unchanged.
"""
import json
import logging

from langsmith import traceable
from openai import OpenAI

from backend.agents.schemas import CaseFacts, FactsLLMOutput, FactsOutput, to_state
from backend.llm import chat_json
from backend.state import NyayMitraState, initial_state

logger = logging.getLogger("nyaymitra.facts")

FACTS_PROMPT = """You maintain the facts sheet of a legal matter for an Indian law firm.
You receive the current facts sheet (JSON) and the newest message from the lawyer.
Return the UPDATED sheet as JSON:
{"summary": "...", "items": [{"category": "...", "text": "...", "source": "user|lawyer"}], "changes": ["..."]}

Rules:
- Record only facts about THIS matter: parties and their roles, dates and durations, amounts, places
  (state, district, court), events, documents the client has, what the client wants.
  Questions, requests ("draft a notice"), legal analysis and statements of law are not facts.
- Never invent, infer or assume a fact. If something is unclear, leave it out.
- Keep every existing item unless the newest message corrects or contradicts it. Then replace that
  item with the corrected fact and record it in "changes", e.g. "Service corrected to 2 years (was 3)".
- Items with "source": "lawyer" were typed by the lawyer: change them only if the newest message
  explicitly corrects them, and keep their source as "lawyer". New items get "source": "user".
- One fact per item, short (under 300 characters), in the language the user wrote it in
  (do not translate Hindi to English or the reverse).
- At most 40 items; combine closely related ones if needed.
- "category": one of parties, dates, amounts, place, events, documents, client_goal, other.
- "summary": 1-3 sentences in English describing the matter so far (used for legal search).
- "changes": short notes on what the newest message added or corrected; [] if nothing changed.
- If the newest message has no new facts, return the current sheet unchanged with "changes": []."""


def format_facts(facts: dict, *, heading: str = "Known facts of the matter") -> str:
    """Prompt-ready text of a facts sheet ('' when empty)."""
    sheet = CaseFacts.model_validate(facts or {})
    if not sheet.items and not sheet.summary:
        return ""
    lines = [f"{heading}:"]
    if sheet.summary:
        lines.append(f"Summary: {sheet.summary}")
    for item in sheet.items:
        tag = " (entered by lawyer)" if item.source == "lawyer" else ""
        lines.append(f"- [{item.category}] {item.text}{tag}")
    return "\n".join(lines)


def _keep_lawyer_source(new: CaseFacts, old: CaseFacts) -> None:
    """The LLM may drop the 'lawyer' tag on an unchanged item; restore it by exact text."""
    lawyer_texts = {i.text.casefold() for i in old.items if i.source == "lawyer"}
    for item in new.items:
        if item.text.casefold() in lawyer_texts:
            item.source = "lawyer"


def update_facts(previous: dict, message: str):
    """LLM merge of `message` into the `previous` sheet. Returns (FactsLLMOutput, Usage); raises on failure."""
    old = CaseFacts.model_validate(previous or {})
    user = (f"Current facts sheet:\n{json.dumps(old.model_dump(), ensure_ascii=False)}\n\n"
            f"Newest message:\n{message}")
    data, usage = chat_json(OpenAI, FACTS_PROMPT, user, max_tokens=1200, temperature=0.0)
    new = FactsLLMOutput.model_validate(data)
    _keep_lawyer_source(new, old)
    return new, usage


@traceable(name="Facts Agent")
def facts_agent(state: NyayMitraState) -> dict:
    previous = CaseFacts.model_validate(state.get("case_facts") or {})
    unchanged = previous.model_dump()
    try:
        new, usage = update_facts(unchanged, state.get("user_query", ""))
    except Exception as e:
        logger.warning("Facts update unavailable: %s", e)
        return to_state(FactsOutput(case_facts=unchanged, facts_status="unavailable"))

    dropped = {i.text.casefold() for i in previous.items} - {i.text.casefold() for i in new.items}
    if dropped and not new.changes:
        # Items vanished without an explained correction: treat as a bad merge, keep the old sheet
        logger.warning("Facts update dropped %d item(s) without changes; keeping previous sheet", len(dropped))
        return to_state(FactsOutput(case_facts=unchanged, facts_status="unchanged", tokens_used=usage.total))

    sheet = CaseFacts(summary=new.summary, items=new.items).model_dump()
    status = "updated" if sheet != unchanged else "unchanged"
    logger.info("Facts %s: %d item(s), %d change(s)", status, len(new.items), len(new.changes))
    return to_state(FactsOutput(case_facts=sheet, facts_changes=new.changes if status == "updated" else [],
                                facts_status=status, tokens_used=usage.total))


if __name__ == "__main__":   # paid: real OpenAI call
    logging.basicConfig(level=logging.INFO)
    s1 = facts_agent(initial_state(user_query="Client Ramesh was fired from a Lucknow factory without notice after 3 years."))
    print(json.dumps(s1, ensure_ascii=False, indent=2))
    s2 = facts_agent(initial_state(user_query="Correction: he worked there 2 years, and he has his appointment letter.",
                                   case_facts=s1["case_facts"]))
    print(json.dumps(s2, ensure_ascii=False, indent=2))
