"""
Which queries research sends to retrieval. No paid APIs.
Run: pytest tests/test_research_queries.py -v
"""
from backend.agents import research
from backend.state import initial_state


def capture(monkeypatch):
    seen = {}

    def fake_search(query, domain=None, extra_queries=None, **kw):
        seen["query"], seen["extra"] = query, extra_queries
        return []
    monkeypatch.setattr(research.hybrid_rag, "search", fake_search)
    return seen


def test_follow_up_also_searches_the_matter_summary(monkeypatch):
    # E2E 2026-11-30: "Correction: he worked 3 years" alone retrieved s.66, not s.70
    seen = capture(monkeypatch)
    research.research_agent(initial_state(
        user_query="Correction: he actually worked there for 3 years, not 2.",
        search_query_en="employee worked 3 years appointment letter",
        search_terms_en="continuous service",
        case_facts={"summary": "Factory worker in Kanpur dismissed without notice or retrenchment "
                               "compensation after three years of service.", "items": []},
    ))
    assert seen["extra"] == [
        "employee worked 3 years appointment letter",
        "continuous service",
        "Factory worker in Kanpur dismissed without notice or retrenchment compensation after three years of service.",
    ]


def test_no_summary_no_extra_query(monkeypatch):
    seen = capture(monkeypatch)
    research.research_agent(initial_state(user_query="What is BNS 318?", search_query_en="BNS section 318 cheating"))
    assert seen["extra"] == ["BNS section 318 cheating"]


def test_duplicates_and_the_question_itself_are_not_repeated(monkeypatch):
    seen = capture(monkeypatch)
    research.research_agent(initial_state(
        user_query="landlord kept deposit", search_query_en="landlord kept deposit",
        search_terms_en="security deposit", case_facts={"summary": "security deposit", "items": []}))
    assert seen["extra"] == ["security deposit"]
