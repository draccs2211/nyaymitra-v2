"""
Sources list names the documents the answer was grounded on (not just "the corpus").
No paid APIs. Run: pytest tests/test_sources.py -v
"""
import json

import pytest

from backend.agents.analysis import (MAX_RESEARCH_CHUNK_CHARS, MAX_RESEARCH_DOCS, context_documents,
                                     prompt_research_docs)
from backend.agents.verification import MAX_SOURCES, build_sources_list, case_law_links, source_label
from backend.state import initial_state
from tests.test_agent_outputs import analysis_json, fake_openai


def doc(i, **meta):
    return {"id": f"d{i}", "content": f"text {i}", "metadata": meta}


STATUTE = {"doc_type": "statute_section", "act": "The Industrial Relations Code, 2020", "section": "70",
           "source_url": "https://example.gov.in", "jurisdiction": "IN"}


class TestSourceLabel:
    @pytest.mark.parametrize("meta, expected", [
        (STATUTE, "Industrial Relations Code, 2020 — Section 70"),
        ({**STATUTE, "act": "The Limitation Act, 1963", "section": "Article 113"},
         "Limitation Act, 1963 — Article 113"),
        ({"doc_type": "ipc_section", "act": "Indian Penal Code, 1860", "section": "420"},
         "Indian Penal Code, 1860 — Section 420 (with BNS equivalent)"),
        ({"doc_type": "act", "act": "Consumer Protection Act, 2019",
          "source_name": "NyayMitra curated summary (unverified — check official text)"},
         "Consumer Protection Act, 2019 — curated summary (unverified)"),
        ({"doc_type": "act", "act": "Right to Information Act, 2005", "source_name": "India Code"},
         "Right to Information Act, 2005 — summary"),
        ({"doc_type": "legal_guidance", "topic": "security_deposit", "jurisdiction": "IN-UP"},
         "Guidance: Security deposit [UP only]"),
        ({"doc_type": "helplines", "topic": "emergency"}, "Emergency helplines"),
        ({"doc_type": "case_law", "court": "Supreme Court of India", "date": "2019-04-01"},
         "Supreme Court of India 2019-04-01"),
        ({}, "NyayMitra legal corpus"),
    ])
    def test_labels(self, meta, expected):
        assert source_label(meta) == expected


class TestBuildSourcesList:
    def test_named_deduplicated_in_order(self):
        docs = [doc(1, **STATUTE), doc(2, **STATUTE), doc(3, doc_type="legal_guidance", topic="retrenchment")]
        assert build_sources_list(docs) == [
            "Industrial Relations Code, 2020 — Section 70", "Guidance: Retrenchment"]

    def test_capped(self):
        docs = [doc(i, doc_type="statute_section", act="BNS, 2023", section=str(i), source_url="https://x")
                for i in range(20)]
        assert len(build_sources_list(docs)) == MAX_SOURCES


class TestCaseLaw:
    """Indian Kanoon results go in their own list (shown under the 'powered by IKanoon' logo),
    never in the sources list or the answer text."""

    def test_links_capped_and_need_url(self):
        cases = [{"title": "No link"}] + [{"title": f"C{i}", "court": "SC", "date": "2020-01-01",
                                            "url": f"https://indiankanoon.org/doc/{i}/", "snippet": "x"}
                                           for i in range(5)]
        out = case_law_links(cases)
        assert [c["title"] for c in out] == ["C0", "C1", "C2"]
        assert set(out[0]) == {"title", "court", "date", "url", "snippet"}

    def test_snippet_whitespace_and_length(self):
        from backend.agents.verification import MAX_SNIPPET_CHARS
        long = {"title": "A v B", "url": "https://indiankanoon.org/doc/1/", "snippet": "  refund   of\n deposit " + "word " * 200}
        out = case_law_links([long, {"title": "C v D", "url": "https://indiankanoon.org/doc/2/"}])
        assert out[0]["snippet"].startswith("refund of deposit word") and out[0]["snippet"].endswith(" …")
        assert len(out[0]["snippet"]) <= MAX_SNIPPET_CHARS + 2
        assert out[1]["snippet"] == ""

    def test_not_in_sources_or_answer_text(self):
        from backend.agents.verification import verification_agent
        state = initial_state(final_response="x" * 300, research_results=[doc(1, **STATUTE)],
                              kanoon_cases=[{"title": "A v B", "url": "https://indiankanoon.org/doc/1/"}])
        out = verification_agent(state)
        assert not any("indiankanoon" in s for s in out["verified_sources"])
        assert "indiankanoon" not in out["final_response"]

    def test_fallback_when_nothing_retrieved(self):
        assert build_sources_list([]) == ["General legal knowledge — verify from official sources"]


class TestContextDocuments:
    def test_cited_first_then_top_research(self):
        research = [doc(i, doc_type="legal_guidance", topic=f"t{i}") for i in range(6)]
        cited = [doc(100 + i, **{**STATUTE, "section": "318", "act": "Bharatiya Nyaya Sanhita, 2023"})
                 for i in range(3)]                          # 3 chunks of one provision -> one entry
        docs = context_documents(initial_state(research_results=research, cited_sections=cited))
        assert [d["id"] for d in docs] == ["d100"] + [f"d{i}" for i in range(MAX_RESEARCH_DOCS)]

    def test_chunks_of_one_section_take_one_place(self):
        # answer eval 2026-12-07: two chunks of BNSS s.144 pushed the Senior Citizens Act out of the prompt
        bnss = {**STATUTE, "act": "Bharatiya Nagarik Suraksha Sanhita, 2023", "section": "144"}
        sca = {**STATUTE, "act": "Maintenance and Welfare of Parents and Senior Citizens Act, 2007"}
        research = [doc(1, doc_type="legal_guidance", topic="maintenance"),
                    {**doc(2, **bnss), "content": "part one " + "x" * 2000},
                    {**doc(3, **bnss), "content": "part two"},
                    doc(4, **{**sca, "section": "5"}), doc(5, **{**sca, "section": "4"})]
        research += [doc(10 + i, doc_type="legal_guidance", topic=f"extra{i}") for i in range(MAX_RESEARCH_DOCS)]
        docs = prompt_research_docs(initial_state(research_results=research))
        assert [d["id"] for d in docs] == (["d1", "d2", "d4", "d5"] + [f"d{10 + i}" for i in range(MAX_RESEARCH_DOCS)])[
            :MAX_RESEARCH_DOCS]
        assert "d4" in [d["id"] for d in docs]                       # the Senior Citizens Act is in
        assert docs[1]["content"] == "part one " + "x" * (MAX_RESEARCH_CHUNK_CHARS - 9) + "\npart two"
        labels = build_sources_list(context_documents(initial_state(research_results=research)))
        assert len(labels) == len(set(labels)) == MAX_RESEARCH_DOCS

    def test_documents_without_section_are_not_merged(self):
        research = [doc(i, doc_type="legal_guidance", topic="same") for i in range(MAX_RESEARCH_DOCS + 2)]
        docs = prompt_research_docs(initial_state(research_results=research))
        assert [d["id"] for d in docs] == [f"d{i}" for i in range(MAX_RESEARCH_DOCS)]


@pytest.mark.asyncio
async def test_pipeline_answer_lists_named_sources(monkeypatch):
    from backend.agents import analysis, orchestrator, research
    from backend.pipeline import run_pipeline

    monkeypatch.setattr(orchestrator, "OpenAI", fake_openai(json.dumps(
        {"legal_domain": "labour", "requested_actions": ["research"], "language": "en"})))
    monkeypatch.setattr(analysis, "OpenAI", fake_openai(analysis_json()))
    monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: [
        {"id": "irc:70", "content": "No worker ... shall be retrenched ...", "metadata": STATUTE}])
    r = await run_pipeline("fired without notice after 2 years", "s", "u")
    assert "Industrial Relations Code, 2020 — Section 70" in r["verified_sources"]
    assert "Industrial Relations Code, 2020 — Section 70" in r["final_response"]
    assert "NyayMitra Legal Database" not in r["final_response"]


def test_api_response_carries_case_law():
    from backend.main import _to_response
    res = _to_response({"final_response": "x", "next_steps": [], "kanoon_cases": [
        {"title": "A v B", "court": "Supreme Court", "date": "2020-01-01",
         "url": "https://indiankanoon.org/doc/1/", "snippet": "headline"}]}, "s", 0)
    assert res.case_law == [{"title": "A v B", "court": "Supreme Court", "date": "2020-01-01",
                             "url": "https://indiankanoon.org/doc/1/", "snippet": "headline"}]
