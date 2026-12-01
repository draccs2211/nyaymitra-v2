"""
Live analysis checks against real OpenAI (gpt-4o-mini), 1 call per test.
Run only deliberately: pytest tests/test_analysis_live.py -m paid -v -s
"""
import re

import pytest

from tests.test_pipeline import make_state

pytestmark = pytest.mark.paid

RESEARCH = [   # metadata as in data/legal_corpus/curated_summaries.jsonl
    {"id": "ipc_section:1", "content": "Section 406 IPC / Section 316 BNS - Criminal breach of trust: "
     "imprisonment up to 3 years or fine or both.",
     "metadata": {"doc_type": "ipc_section", "act": "The Indian Penal Code, 1860", "section": "406",
                  "repealed_from": "2024-07-01", "repealed_by": "The Bharatiya Nyaya Sanhita, 2023"}},
    {"id": "legal_guidance:1", "content": "Security deposit return: tenant can file complaint in Rent "
     "Control Court; legal notice may be sent before filing.",
     "metadata": {"doc_type": "legal_guidance", "topic": "security_deposit", "jurisdiction": "IN-UP"}},
]

VERDICT = re.compile(r"\b(strong|weak)\s+case\b|\bcase is (strong|weak)\b|\blikely to (win|lose|succeed|fail)\b",
                     re.IGNORECASE)


RESEARCH_LABOUR = [
    {"id": "irc:70", "content": "Section 70 — Conditions precedent to retrenchment of workers. No worker employed "
     "in any industry who has been in continuous service for not less than one year under an employer shall be "
     "retrenched by that employer until— (a) the worker has been given one month's notice in writing indicating "
     "the reasons for retrenchment ... (b) the worker has been paid, at the time of retrenchment, compensation ...",
     "metadata": {"act": "The Industrial Relations Code, 2020", "section": "70", "doc_type": "statute_section"}},
]


@pytest.mark.parametrize("query,language,domain,research", [
    ("Client vacated a rented flat in Lucknow 3 months ago; landlord refuses to return Rs 50,000 deposit. "
     "How strong is our case?", "en", "property", RESEARCH),
    ("मुवक्किल ने 3 महीने पहले लखनऊ में किराए का फ्लैट खाली किया; मकान मालिक 50,000 रुपये जमा राशि नहीं लौटा रहा।",
     "hi", "property", RESEARCH),
    ("My client worked 2 years at a Kanpur factory and was dismissed without notice or retrenchment "
     "compensation. What are his remedies and by when must he act?", "en", "labor", RESEARCH_LABOUR),
])
def test_structured_no_verdict_no_guessed_time_limits(query, language, domain, research):
    from backend.agents.analysis import analysis_agent
    from backend.utils.citations import find_unverified_durations, research_context
    state = make_state(user_query=query, language=language, legal_domain=domain, research_results=research)
    out = analysis_agent(state)
    print("\n" + out["final_response"][:1800])
    print("unverified:", out["analysis_unverified_citations"])
    ca = out["case_analysis"]
    assert "error" not in ca, ca.get("error")
    assert ca["summary"] and ca["missing_facts"] and ca["questions_for_lawyer"]
    assert not VERDICT.search(out["final_response"]), "verdict language in analysis"
    if language == "hi":
        assert re.search(r"[ऀ-ॿ]", ca["summary"])
    guessed = find_unverified_durations([out["final_response"]], research_context(state) + "\n" + query)
    assert guessed == [], f"time limits not in the sources: {guessed}"
    if research is RESEARCH and "406" in out["final_response"]:
        # IPC is repealed (BNS from 2024-07-01): if criminal breach of trust is raised, BNS 316 must be cited
        assert "316" in out["final_response"], "cited repealed IPC 406 without BNS 316"
    assert not any("Guidance:" in law or "Background note" in law for law in ca.get("applicable_law", [])), \
        "listed a guidance note as applicable law"
    if research is RESEARCH_LABOUR:
        assert "Industrial Disputes Act" not in out["final_response"], "attributed s.70 to the repealed ID Act"
