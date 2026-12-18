"""
A retrieved section goes into the analysis prompt with its whole text, not only the chunks search found.
Found 2026-12-15 on the live site (unpaid salary): Code on Wages s.45 was cited, but its sub-section (6),
the three-year limit, never reached the prompt, so the answer asked which limitation period applies.
No paid APIs. Run: pytest tests/test_whole_sections.py -v
"""
import re
from collections import defaultdict

import pytest

from backend.agents import analysis
from backend.agents.verification import build_sources_list
from backend.data_loader import CORPUS_DIR, build_documents
from backend.rag.provisions import MAX_SECTION_CHARS, join_parts, section_chunks, section_text, whole_sections
from backend.state import initial_state
from backend.utils.citations import find_unverified_durations, research_context

WAGES = "The Code on Wages, 2019"


@pytest.fixture(scope="module")
def docs():
    return build_documents()


def part(n, total, text, note="", section="9"):
    heading = f"Test Act, 2020 — Section {section}: Title (part {n}/{total})"
    return {"id": f"t:{section}:{n}", "content": "\n".join(x for x in (heading, note, text) if x),
            "metadata": {"act": "Test Act, 2020", "section": section, "doc_type": "statute_section"}}


class TestJoinParts:
    def test_heading_note_and_overlap_once(self):
        note = "[NOTE: declared ultra vires]"
        out = join_parts([part(1, 2, "(1) one\n(2) two", note), part(2, 2, "(2) two\n(3) three", note)])
        assert out.split("\n")[1:] == [note, "(1) one", "(2) two", "(3) three"]

    def test_gap_is_marked(self):
        out = join_parts([part(1, 3, "(1) one"), part(3, 3, "(3) three")])
        assert out.split("\n")[1:] == ["(1) one", "[...]", "(3) three"]

    def test_empty(self):
        assert join_parts([]) == ""


class TestSectionText:
    def test_long_section_keeps_the_retrieved_part_and_the_start(self):
        chunks = [part(i, 9, f"<{i}> " + "x" * 1400) for i in range(1, 10)]
        out = section_text(chunks, keep=["t:9:8"])
        assert "<1>" in out and "<8>" in out and "<7>" not in out
        assert out.index("<1>") < out.index("[...]") < out.index("<8>")
        assert len(out) <= MAX_SECTION_CHARS

    def test_size_is_counted_on_the_joined_text(self):
        # overlapping chunks: 4 x ~1,060 characters as stored, ~2,140 once joined
        lines = [f"({i}) " + "z" * 500 for i in range(1, 5)]
        chunks = [part(i, 4, "\n".join(lines[max(0, i - 2):i])) for i in range(1, 5)]
        out = section_text(chunks, max_chars=2400)
        assert "(4) " in out and "[...]" not in out

    def test_bns_303_is_given_with_its_punishment(self, docs):
        # lawyer test 2026-12-15: s.303(2), the last part, was cut and the answer gave the punishment for murder
        chunks = section_chunks("The Bharatiya Nyaya Sanhita, 2023", "303", docs)
        assert len(chunks) > 1
        assert "Whoever commits theft shall be punished" in section_text(chunks)

    def test_one_oversized_chunk_is_still_given(self):
        assert "y" * 50 in section_text([part(1, 1, "y" * 50)], max_chars=10)


def test_whole_corpus_is_rebuilt_exactly(docs):
    """Every section's joined parts equal the Act file's own text (spaces aside): nothing lost or doubled."""
    source = {}
    for path in CORPUS_DIR.glob("*.md"):
        text = path.read_text(encoding="utf-8-sig")
        if not text.startswith("---"):
            continue
        source[re.search(r"(?m)^act:\s*(.+?)\s*$", text).group(1)] = re.sub(r"(?m)^>\s?|\s+", "", text)
    groups = defaultdict(list)
    for d in docs:
        if d["metadata"]["doc_type"] == "statute_section":
            groups[(d["metadata"]["act"], d["metadata"]["section"])].append(d)
    checked, wrong = 0, []
    for (act, section), chunks in groups.items():
        if len(chunks) < 2 or act not in source or "[NOTE:" in chunks[0]["content"]:
            continue
        body = re.sub(r"\s+", "", join_parts(sorted(chunks, key=lambda c: int(
            re.search(r"\(part (\d+)/", c["content"]).group(1)))).split("\n", 1)[1])
        checked += 1
        if body not in source[act]:
            wrong.append((act, section))
    assert checked > 2000
    assert wrong == []


class TestUnpaidWages:
    """The live case: search returned only the first chunk of s.45."""

    @pytest.fixture
    def state(self, docs):
        first = section_chunks(WAGES, "45", docs)[:1]
        assert "three years" not in first[0]["content"]
        return initial_state(user_query="salary not paid for two months", research_results=first,
                             whole_sections=whole_sections(first, docs))

    def test_prompt_has_the_time_limit(self, state):
        prompt = analysis._build_prompt(state)
        assert "within a period of three years from the date on which claims" in prompt
        assert "ten times of the claim determined" in prompt
        assert prompt.count("Section 45: Claims under Code") == 1

    def test_guard_allows_it(self, state):
        assert find_unverified_durations(["File the claim within three years."], research_context(state)) == []

    def test_one_source_and_result_count_unchanged(self, state):
        assert build_sources_list(analysis.context_documents(state)) == ["Code on Wages, 2019 — Section 45"]
        assert len(state["research_results"]) == 1        # verification's confidence counts these

    def test_research_agent_returns_it(self, docs, monkeypatch):
        from backend.agents import research
        first = section_chunks(WAGES, "45", docs)[:1]
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: first)
        monkeypatch.setattr(research.hybrid_rag, "corpus_docs", lambda: docs)
        out = research.research_agent(initial_state(user_query="salary not paid", legal_domain="labour"))
        assert ["three years" in d["content"] for d in out["whole_sections"]] == [True]

    def test_cited_section_comes_whole_too(self, docs):
        state = initial_state(user_query="Code on Wages s.45", cited_sections=section_chunks(WAGES, "45", docs))
        assert "within a period of three years" in analysis._build_prompt(state)


def test_no_statute_chunk_is_cut(docs):
    assert max(len(d["content"]) for d in docs) <= analysis.MAX_RESEARCH_CHUNK_CHARS


def test_single_chunk_sections_and_notes_need_no_whole_text(docs):
    s59 = section_chunks(WAGES, "59", docs)
    guidance = [{"id": "g", "content": "x", "metadata": {"doc_type": "legal_guidance", "topic": "wages"}}]
    assert whole_sections(s59 + guidance, docs) == []
