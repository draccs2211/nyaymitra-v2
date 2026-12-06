"""
Rerank query = question + English rewrite + statutory terms (experiment 2026-12-07 on the answer-eval
golden set: expected provision in the top 3 for 20/25 items vs 17/25 with the question alone).
No paid APIs. Run: pytest tests/test_rerank_query.py -v
"""
from backend.agents import research
from backend.rag.hybrid_search import hybrid_rag
from tests.test_pipeline import make_state


def test_research_passes_question_rewrite_and_terms(monkeypatch):
    seen = []
    monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: seen.append(kw) or [])
    research.research_agent(make_state(
        user_query="Client ka cheque bounce ho gaya", search_query_en="dishonoured cheque remedies",
        search_terms_en="dishonour of cheque, insufficiency of funds",
        case_facts={"summary": "Cheque of Rs 75,000 returned unpaid", "items": []}))
    assert seen[0]["rerank_query"] == ("Client ka cheque bounce ho gaya\ndishonoured cheque remedies\n"
                                       "dishonour of cheque, insufficiency of funds")      # facts summary not in it
    assert "Cheque of Rs 75,000 returned unpaid" in seen[0]["extra_queries"]             # still searched


def test_research_without_rewrites_reranks_on_the_question(monkeypatch):
    seen = []
    monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: seen.append(kw) or [])
    research.research_agent(make_state(user_query="Landlord kept the deposit"))
    assert seen[0]["rerank_query"] == "Landlord kept the deposit"


def test_search_reranks_with_rerank_query(monkeypatch):
    docs = [{"id": "a", "content": "x", "metadata": {"domain": "general"}}]
    monkeypatch.setattr(hybrid_rag, "retrieve", lambda queries, top_k: docs)
    used = []
    monkeypatch.setattr(hybrid_rag, "rerank", lambda q, d, top_k: used.append(q) or d)
    hybrid_rag.search("question", extra_queries=["rewrite"], rerank_query="question\nrewrite\nterms")
    hybrid_rag.search("question")
    assert used == ["question\nrewrite\nterms", "question"]
