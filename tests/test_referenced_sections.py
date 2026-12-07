"""
Sections that the provisions shown to analysis refer to by number ("under section 4") join the legal context.
Found 2026-12-07 (answer eval senior-en): Senior Citizens Act s.5 reached the answer, s.4 (who may claim)
did not, although s.5(1) reads "An application for maintenance under section 4".
No paid APIs. Run: pytest tests/test_referenced_sections.py -v
"""
import pytest

from backend.agents import analysis
from backend.rag.provisions import MAX_REFERENCED_SECTIONS, referenced_sections, section_references
from backend.state import initial_state
from backend.utils.citations import research_context

SCA = "The Maintenance and Welfare of Parents and Senior Citizens Act, 2007"


def sec(act, section, text, part="", doc_type="statute_section"):
    return {"id": f"{act}:{section}{part}", "content": text,
            "metadata": {"act": act, "section": section, "doc_type": doc_type}}


class TestSectionReferences:
    @pytest.mark.parametrize("text, expected", [
        ("(1) An application for maintenance under section 4, may be made", ["4"]),
        ("relative referred to in clause (g) of section 2", ["2"]),
        ("an order under sub-section (2) of section 9 of this Act", ["9"]),
        ("as provided in section 4A and section 4A", ["4A"]),
        ("maintenance under section 125 of the Code of Criminal Procedure, 1973", []),
        ("as defined in section 2(i) of the Persons With Disabilities Act", []),
        ("under section 3 of that Act", []),
        ("Subs. by Act 37 of 2002, s. 2, for words", []),               # footnotes are not read
        ("no reference here", []),
    ])
    def test_forms(self, text, expected):
        assert section_references(text) == expected


class TestReferencedSections:
    CORPUS = [sec(SCA, "4", "Section 4 part one", "a"), sec(SCA, "4", "Section 4 part two", "b"),
              sec(SCA, "5", "An application for maintenance under section 4, may be made"),
              sec(SCA, "2", "Definitions"), sec("Other Act, 2000", "4", "other Act s.4")]

    def test_adds_the_first_chunk_of_the_referenced_section(self):
        shown = [sec(SCA, "5", "An application for maintenance under section 4, may be made")]
        [ref] = referenced_sections(shown, self.CORPUS)
        assert ref["metadata"]["act"] == SCA and ref["metadata"]["section"] == "4"
        assert ref["content"] == "Section 4 part one"
        assert ref["source"] == "reference" and ref["referenced_by"] == "s.5"

    def test_skips_shown_excluded_missing_and_non_statute(self):
        shown = [sec(SCA, "5", "under section 4 and section 77"), sec(SCA, "4", "Section 4 part one"),
                 sec(SCA, "", "guidance under section 2", doc_type="legal_guidance")]
        assert referenced_sections(shown, self.CORPUS) == []          # s.4 shown, s.77 not in the corpus
        only5 = [sec(SCA, "5", "under section 4")]
        assert referenced_sections(only5, self.CORPUS, exclude=[sec(SCA, "4", "cited by the user")]) == []

    def test_reads_the_whole_section_not_only_the_chunk_shown(self):
        shown = [sec(SCA, "5", "Explanation.- For the purposes of this section ...", "b")]   # a later part
        assert [r["metadata"]["section"] for r in referenced_sections(shown, self.CORPUS)] == ["4"]

    def test_limit(self):
        shown = [sec(SCA, "6", "under section 4 and clause (a) of section 2")]       # s.6 not in CORPUS: own text
        assert [r["metadata"]["section"] for r in referenced_sections(shown, self.CORPUS)] == ["4", "2"]
        assert len(referenced_sections(shown, self.CORPUS, limit=1)) == 1
        assert MAX_REFERENCED_SECTIONS == 2

    def test_real_corpus_senior_citizens_s5_brings_s4(self):
        from backend.data_loader import build_documents
        docs = build_documents()
        shown = [d for d in docs if d["metadata"].get("act") == SCA and d["metadata"].get("section") == "5"][:1]
        refs = referenced_sections(shown, docs)
        assert [r["metadata"]["section"] for r in refs][:1] == ["4"]
        assert "Maintenance of parents and senior citizens" in refs[0]["content"]


class TestAnalysisUsesThem:
    def state(self):
        s5 = sec(SCA, "5", "An application for maintenance under section 4, may be made")
        s4 = {**sec(SCA, "4", "4. (1) A senior citizen including parent ... " + "x" * 2000),
              "source": "reference", "referenced_by": "s.5"}
        return initial_state(research_results=[s5], referenced_sections=[s4])

    def test_prompt_shows_the_referenced_section(self):
        prompt = analysis._build_prompt(self.state())
        assert "Sections the provisions above refer to (same Act, official text):" in prompt
        assert f"(referred to by s.5) [{SCA.removeprefix('The ')} — Section 4]" in prompt
        assert "x" * (analysis.MAX_RESEARCH_CHUNK_CHARS + 1) not in prompt

    def test_sources_and_citation_guard_include_it(self):
        state = self.state()
        assert [d["metadata"]["section"] for d in analysis.context_documents(state)] == ["5", "4"]
        assert "A senior citizen including parent" in research_context(state)

    def test_no_block_without_references(self):
        prompt = analysis._build_prompt(initial_state(research_results=[sec(SCA, "9", "order")]))
        assert "refer to (same Act" not in prompt


def test_research_agent_returns_referenced_sections(monkeypatch):
    from backend.agents import research
    from backend.data_loader import build_documents
    docs = build_documents()
    s5 = [d for d in docs if d["metadata"].get("act") == SCA and d["metadata"].get("section") == "5"][:1]
    monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: s5)
    monkeypatch.setattr(research.hybrid_rag, "corpus_docs", lambda: docs)
    out = research.research_agent(initial_state(user_query="maintenance from sons", legal_domain="family"))
    assert [r["metadata"]["section"] for r in out["referenced_sections"]][:1] == ["4"]
