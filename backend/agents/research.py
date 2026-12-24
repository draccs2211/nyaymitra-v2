"""
Research Agent - NyayMitra 2.0

1. Hybrid RAG over the curated corpus (Chroma + BM25 + RRF + rerank)
2. In parallel via MCP (timeout / retry / fallback):
   - indiankanoon.search_case_laws  -> case-law DISCOVERY only (verify before citing);
     queried with the statutory terms / English rewrite, never the user's own text
   - legal_reference.get_ipc_section -> IPC -> BNS mapping for IPC sections found
     in corpus metadata or cited (IPC-qualified) in the query
3. source_status records what each source returned, so the lawyer knows
   when e.g. no case law was searched.
"""
import asyncio
import contextvars
import re
import threading
from typing import Callable, Dict, List, Tuple

from langsmith import traceable
import logging

logger = logging.getLogger("nyaymitra.research")

from backend.agents.schemas import KanoonCase, ResearchOutput, RetrievedDoc, to_state
from backend.agents import doc_guard, relevance
from backend.config import RERANK_TOP_K
from backend.mcp_client import MCPCallError, call_tool, run_sync
from backend.rag.hybrid_search import hybrid_rag
from backend.rag.provisions import acts_in_library, lookup_cited, referenced_sections, whole_sections
from backend.state import NyayMitraState

MAX_KANOON_RESULTS = 5
MAX_SECTION_LOOKUPS = 5

# IPC-qualified section references in the query: "Section 406 IPC", "s. 498A of the IPC",
# "420 IPC", "IPC 302", "धारा 376 IPC". Bare numbers are ignored (amounts, other Acts).
_SEC = r"(\d{1,3}[A-Z]?)"
_IPC = r"(?:IPC|I\.P\.C\.?|Indian Penal Code)"
_QUERY_IPC_PATTERNS = [
    re.compile(rf"(?:section|sec\.?|s\.|धारा)\s*{_SEC}\s*(?:of\s+(?:the\s+)?)?{_IPC}", re.IGNORECASE),
    re.compile(rf"\b{_SEC}\s+{_IPC}\b", re.IGNORECASE),
    re.compile(rf"\b{_IPC}\s+(?:section\s+|sec\.?\s*)?{_SEC}\b", re.IGNORECASE),
]


def ipc_sections_to_lookup(query: str, rag_results: List[dict]) -> List[str]:
    """IPC section numbers from corpus metadata + IPC-qualified query mentions (deduped, capped)."""
    found: List[str] = []

    def add(n: str):
        n = n.strip().upper()
        if n and n not in found:
            found.append(n)

    for pattern in _QUERY_IPC_PATTERNS:
        for m in pattern.findall(query or ""):
            add(m)
    for r in rag_results:
        meta = r.get("metadata") or {}
        if "Indian Penal Code" in meta.get("act", "") and meta.get("section"):
            add(meta["section"])
    return found[:MAX_SECTION_LOOKUPS]


# Indian Kanoon query syntax (API docs): "..." = phrase, ANDD / ORR / NOTT operators, "name:" filters
_KANOON_SYNTAX = re.compile(r'["\\:]|\b(?:ANDD|ORR|NOTT)\b')


def _kanoon_words(text: str) -> str:
    """Plain words only: no quotes, operators or filters taken from LLM output."""
    return " ".join(_KANOON_SYNTAX.sub(" ", text or "").split())


# Courts searched (Indian Kanoon `doctypes:` values, API documentation read 2026-12-24; comma-separated
# values are allowed). Without a filter Indian Kanoon also returns sections of Acts and Constitution
# articles, which are not case law (live check 2026-12-09). Owner's choice 2026-12-24: the Supreme
# Court, the High Court of the state the lawyer chose (all High Courts for central law only) and the
# tribunals of laws in the corpus; district courts are left out. Live check 2026-12-24: all tribunals
# (`tribunals`) brought 2 tax tribunals (CESTAT, ITAT) into 5 results on a tenant's deposit, so only
# the consumer commissions (Consumer Protection Act), the Central Administrative Tribunal and the
# National Green Tribunal are searched.
TRIBUNAL_DOCTYPES = "consumer,cat,greentribunal"
KANOON_DOCTYPES = f"supremecourt,highcourts,{TRIBUNAL_DOCTYPES}"
HIGH_COURT_DOCTYPES = {
    "IN-UP": "allahabad,lucknow",            # Allahabad High Court and its Lucknow bench
    "IN-DL": "delhi",
    "IN-MH": "bombay",
    "IN-KA": "karnataka",
    "IN-TN": "chennai",                      # Madras High Court
    "IN-WB": "kolkata,kolkata_app",          # Calcutta High Court (original and appellate side)
    "IN-GJ": "gujarat",
    "IN-RJ": "rajasthan,jodhpur",            # Rajasthan High Court (Jaipur bench, Jodhpur seat)
    "IN-MP": "madhyapradesh",
    "IN-BR": "patna",
    "IN-HR": "punjab",                       # Punjab and Haryana High Court
    "IN-PB": "punjab",
    "IN-KL": "kerala",
}


def case_law_doctypes(jurisdiction: str) -> str:
    """The courts searched for a question: the state's High Court when the lawyer chose a state."""
    high_court = HIGH_COURT_DOCTYPES.get((jurisdiction or "").upper())
    return f"supremecourt,{high_court},{TRIBUNAL_DOCTYPES}" if high_court else KANOON_DOCTYPES


def case_law_query(state: NyayMitraState) -> str:
    """What Indian Kanoon is asked: never the client's own words (data minimisation).

    The orchestrator's statutory terms carry no facts or names by design; its English
    rewrite of the issue is the fallback. With neither, case law is not searched.
    The terms go as plain words. Live check 2026-12-09 (8 golden questions): quoted phrases
    joined with ORR took 2-18 s (past the MCP timeout) and ranked no better than plain words
    (1-3 s; better for consumer, injunction and cheque questions), so ORR is not used.
    """
    for text in (state.get("search_terms_en"), state.get("search_query_en")):
        q = _kanoon_words((text or "").replace(",", " "))
        if q:
            return q
    return ""


# Outcome of the last Indian Kanoon search in this process, for /ready and the firm admin page:
# a refused token or an empty prepaid balance otherwise only shows as a line under each answer.
_case_law_last: Dict[str, str] = {}


def _note_case_law(status: str) -> None:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if status == "ok":
        _case_law_last.clear()
        _case_law_last["last_ok_at"] = now
    elif status in ("auth_failed", "error", "unavailable"):
        _case_law_last.update(last_error=status, last_error_at=now)


def case_law_status() -> Dict[str, str]:
    """'off' (no key), 'refused' (last search: HTTP 403, token or balance), 'error' (last search failed
    otherwise) or 'ok' (last search worked, or none yet), with the times of the last success/failure."""
    from backend.mcp_servers.indiankanoon_mcp import INDIAN_KANOON_API_KEY
    if not INDIAN_KANOON_API_KEY:
        return {"state": "off"}
    err = _case_law_last.get("last_error")
    state = "refused" if err == "auth_failed" else "error" if err else "ok"
    return {"state": state, **{k: v for k, v in _case_law_last.items() if k != "last_error"}}


async def _search_case_law(query: str, doctypes: str = KANOON_DOCTYPES) -> Tuple[List[dict], str]:
    cases, status = await _search_case_law_once(query, doctypes)
    _note_case_law(status)
    return cases, status


async def _search_case_law_once(query: str, doctypes: str = KANOON_DOCTYPES) -> Tuple[List[dict], str]:
    if not query:
        return [], "skipped"
    try:
        # no retry: every Indian Kanoon search is billed, and a timed-out search may still be charged
        data = await call_tool("indiankanoon", "search_case_laws",
                               {"query": query, "court": doctypes, "max_results": MAX_KANOON_RESULTS},
                               retries=0)
    except MCPCallError as e:
        logger.warning(f"Indian Kanoon unavailable: {e}")
        return [], "unavailable"
    if data.get("status") != "success":
        code = data.get("code")
        return [], code if code in ("not_configured", "auth_failed") else "error"
    cases, titles = [], set()
    for r in data.get("results", []):
        title = " ".join(str(r.get("title") or "").lower().split())
        if title and title in titles:          # the same judgment listed more than once
            continue
        titles.add(title)
        cases.append({k: r.get(k, "") for k in ("title", "citation", "court", "date", "snippet", "url", "tid")})
    return cases, "ok"


async def _lookup_ipc(section: str) -> Tuple[dict, str]:
    try:
        data = await call_tool("legal_reference", "get_ipc_section", {"section_number": section})
    except MCPCallError as e:
        logger.warning(f"legal_reference unavailable for {section}: {e}")
        return {}, "unavailable"
    if data.get("status") != "found":
        return {}, "ok"          # server answered; section just isn't in its quick reference
    content = (
        f"{data['ipc_section']} corresponds to {data['bns_equivalent']}: "
        f"{data.get('description', '')}. Punishment: {data.get('punishment', '')}. "
        f"{data.get('note', '')}"
    ).strip()
    return {
        "id": f"mcp:legal_reference:ipc:{section}",
        "content": content,
        "metadata": {
            "doc_type": "ipc_section",
            "act": "The Indian Penal Code, 1860",
            "section": section,
            "source_name": "legal_reference MCP quick reference (verify official text)",
            "source_url": data.get("official_source", ""),
        },
        "source": "mcp",
    }, "ok"


def _combine(statuses: List[str]) -> str:
    """Worst status wins: unavailable > error > ok; 'skipped' if nothing was called."""
    if not statuses:
        return "skipped"
    for s in ("unavailable", "error"):
        if s in statuses:
            return s
    return "ok"


async def _gather_ipc(sections: List[str]):
    return await asyncio.gather(*[_lookup_ipc(s) for s in sections])


def start_case_law_search(query: str, doctypes: str = KANOON_DOCTYPES) -> Callable[[], Tuple[List[dict], str]]:
    """
    Start the Indian Kanoon search now, on a helper thread, and return a function that waits for its
    (cases, status). It needs only the orchestrator's terms (case_law_query), so it runs while the
    library is searched and the relevance check and document screening are made, instead of after them.
    The same single call as before (no retry: every search is billed); an error is raised by the wait.
    """
    context = contextvars.copy_context()        # request id for the logs, tracing
    box: Dict[str, object] = {}

    def runner() -> None:
        try:
            box["result"] = context.run(asyncio.run, _search_case_law(query, doctypes))
        except BaseException as e:              # re-raised by wait()
            box["error"] = e

    thread = threading.Thread(target=runner, name="case-law-search", daemon=True)
    thread.start()

    def wait() -> Tuple[List[dict], str]:
        thread.join()
        if "error" in box:
            raise box["error"]
        return box["result"]
    return wait


# Session factory for searching case files; None = the app's database (tests set their own)
CASE_DB_FACTORY = None


def search_case_documents(state: NyayMitraState, queries: List[str]) -> List[dict]:
    """Relevant passages of the case's uploaded files ([] without a case or on any error)."""
    case_id = state.get("case_id")
    if not case_id:
        return []
    try:
        from backend.case_files.search import search_case
        if CASE_DB_FACTORY is not None:
            factory = CASE_DB_FACTORY
        else:
            from backend.database.connection import get_db_factory
            factory = get_db_factory()
        db = factory()
        try:
            return search_case(db, case_id, state.get("user_id", ""), queries)
        finally:
            db.close()
    except Exception as e:      # the answer must not fail because the case files can't be searched
        logger.warning("Case file search unavailable: %s", type(e).__name__)
        return []


def cited_labels(cited: List[dict]) -> List[str]:
    """'The Bharatiya Nyaya Sanhita, 2023, section 303 (Theft)' for each provision the user names."""
    labels = []
    for doc in cited:
        m = doc.get("metadata") or {}
        label = f"{m.get('act', '')}, section {m.get('section', '')}" + (f" ({m['topic']})" if m.get("topic") else "")
        if label not in labels:
            labels.append(label)
    return labels


def premise_notes(choice: relevance.Choice, cited: List[dict]) -> List[dict]:
    """[{"provision", "title", "question_says"}] for each named provision the question calls something it is not."""
    by_label: Dict[str, dict] = {}
    for doc in cited:
        by_label.setdefault(cited_labels([doc])[0], doc)
    labels = list(by_label)
    notes = []
    for item in getattr(choice, "misdescribed", None) or []:
        m = by_label[labels[item["n"] - 1]].get("metadata") or {}
        if not m.get("topic"):
            continue                       # no title to set against the question's words
        notes.append({"provision": f"{m.get('act', '')}, section {m.get('section', '')}", "title": m["topic"],
                      "question_says": item["question_says"]})
    return notes


def keep_relevant(query: str, query_en: str, matter: str, pool: List[dict],
                  cited: List[dict] = ()) -> Tuple[relevance.Choice, bool]:
    """(the choice of documents that bear on the question, whether it was made). Without the check (call
    failed) the first RERANK_TOP_K as before, so a search never ends empty because of an outage."""
    if not pool:
        return relevance.Choice([], 0), True
    question = query + (f"\n(In English: {query_en})" if query_en and query_en != query else "")
    # the corpus titles of what the user names: the English rewrite can carry the model's own guess
    # ("punishment for murder under BNS 303"; live check 2026-12-22 kept BNS 103 for "BNS 303")
    named = cited_labels(cited)
    try:
        return relevance.choose(question, matter, pool, named, user_words=query), True
    except Exception as e:
        logger.warning("Relevance check unavailable, search order used: %s", type(e).__name__)
        return relevance.Choice(pool[:RERANK_TOP_K], 0), False


@traceable(name="Research Agent")
def research_agent(state: NyayMitraState) -> dict:
    query = state.get("user_query", "")
    domain = state.get("legal_domain", "general")
    # Case law first: it is independent of the library search below and the slowest outside call
    case_law = start_case_law_search(case_law_query(state), case_law_doctypes(state.get("jurisdiction") or "IN"))

    # Original query + orchestrator's English rewrite + statutory terms, fused (helps
    # Hindi/Hinglish and informal wording against statute text; see retrieval_eval.py).
    # Plus the facts sheet's English summary of the whole matter, so a follow-up such as
    # "correction: he worked 3 years" still retrieves the law for the matter itself
    # (E2E 2026-11-30: the follow-up lost IRC s.70 without it).
    facts_summary = ((state.get("case_facts") or {}).get("summary") or "").strip()
    extra = []
    for q in (state.get("search_query_en", ""), state.get("search_terms_en", ""), facts_summary):
        if q and q not in extra and q != query:
            extra.append(q)
    # Rerank against the question plus its English rewrite and statutory terms (not the facts
    # summary): the user's own words alone missed the provision more often (answer eval 2026-12-07)
    rerank_query = "\n".join(q for q in (query, state.get("search_query_en", ""), state.get("search_terms_en", ""))
                             if q and q.strip())
    expected_acts = (state.get("classification") or {}).get("suggested_acts") or []
    library_acts = acts_in_library(expected_acts, hybrid_rag.corpus_docs())
    pool = hybrid_rag.search(query, domain, extra_queries=extra or None, rerank_top_k=relevance.CANDIDATE_CHUNKS,
                             unranked_top_k=relevance.UNRANKED_CHUNKS, acts=library_acts,
                             jurisdiction=state.get("jurisdiction") or "IN", rerank_query=rerank_query)
    # Provisions the user cites by number: exact corpus text, or reported as not in corpus
    cited, unresolved = lookup_cited(state.get("cited_provisions") or [], hybrid_rag.corpus_docs())
    choice, checked = keep_relevant(query, state.get("search_query_en", ""), facts_summary, pool, cited)
    rag_results, tokens = choice.kept, choice.tokens
    premises = premise_notes(choice, cited)
    case_documents = search_case_documents(state, [query] + extra)
    # sentences in them addressed to an AI are taken out before analysis reads them (K2, lawyer test 2026-12-15)
    case_documents, document_warnings, guard_tokens = doc_guard.screen_excerpts(case_documents)
    # Full text of the retrieved sections: search finds single chunks of them
    whole = whole_sections(rag_results, hybrid_rag.corpus_docs())
    # Sections of the same Act that the provisions analysis will be shown refer to by number
    from backend.agents.analysis import prompt_research_docs
    referenced = referenced_sections(prompt_research_docs({"research_results": rag_results}),
                                     hybrid_rag.corpus_docs(), exclude=cited)
    sections = ipc_sections_to_lookup(query, rag_results)

    ipc_lookups = run_sync(_gather_ipc(sections)) if sections else []
    kanoon_cases, kanoon_status = case_law()
    mcp_sections = [doc for doc, _ in ipc_lookups if doc]

    # Statutory references: corpus IPC docs from this search + MCP IPC->BNS mappings
    corpus_sections = [
        r for r in rag_results if (r.get("metadata") or {}).get("doc_type") == "ipc_section"
    ]
    source_status: Dict[str, str] = {
        "indian_kanoon": kanoon_status,
        "legal_reference": _combine([s for _, s in ipc_lookups]),
    }
    logger.info(f"RAG={len(rag_results)} case_files={len(case_documents)} kanoon={len(kanoon_cases)} "
          f"ipc_lookups={sections} status={source_status}")

    return to_state(ResearchOutput(
        tokens_used=tokens + guard_tokens,
        law_match=relevance.law_match(rag_results, cited, pool, expected_acts, library_acts) if checked else "found",
        library_acts=library_acts,
        research_results=[RetrievedDoc(**r) for r in rag_results],
        kanoon_cases=[KanoonCase(**c) for c in kanoon_cases],
        ipc_sections=[RetrievedDoc(**r) for r in corpus_sections + mcp_sections],
        cited_sections=[RetrievedDoc(**r) for r in cited],
        unresolved_provisions=unresolved,
        referenced_sections=[RetrievedDoc(**r) for r in referenced],
        whole_sections=[RetrievedDoc(**r) for r in whole],
        source_status=source_status,
        case_documents=case_documents,
        document_warnings=document_warnings,
        premise_notes=premises,
    ))
