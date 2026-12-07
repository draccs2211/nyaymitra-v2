"""
Repealed law: corpus metadata marks it, the analysis prompt labels it up front,
the sources list says so. No paid APIs. Run: pytest tests/test_repealed.py -v
"""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.agents import analysis
from backend.agents.verification import source_label
from backend.rag.metadata import DocMetadata
from backend.state import initial_state

IDA = {"doc_type": "legal_guidance", "domain": "labor", "topic": "wrongful_termination",
       "act": "The Industrial Disputes Act, 1947", "repealed_from": "2025-11-21",
       "repealed_by": "The Industrial Relations Code, 2020"}


class TestMetadata:
    def test_valid(self):
        assert DocMetadata.model_validate(IDA).repealed_by == "The Industrial Relations Code, 2020"

    @pytest.mark.parametrize("bad", [
        {"repealed_from": "2025-11-21", "repealed_by": ""},
        {"repealed_from": "", "repealed_by": "The Industrial Relations Code, 2020"},
        {"repealed_from": "21-11-2025"},
    ])
    def test_invalid(self, bad):
        with pytest.raises(ValidationError):
            DocMetadata.model_validate({**IDA, **bad})

    def test_corpus_marks_the_repealed_summaries(self):
        rows = [json.loads(line) for line in
                Path("data/legal_corpus/curated_summaries.jsonl").read_text(encoding="utf-8").splitlines()]
        marked = {r["metadata"]["act"]: (r["metadata"]["repealed_from"], r["metadata"]["repealed_by"])
                  for r in rows if r["metadata"].get("repealed_by")}
        assert marked == {
            "The Payment of Wages Act, 1936": ("2025-11-21", "The Code on Wages, 2019"),
            "The Industrial Disputes Act, 1947": ("2025-11-21", "The Industrial Relations Code, 2020"),
            "The Indian Penal Code, 1860": ("2024-07-01", "The Bharatiya Nyaya Sanhita, 2023"),
            # BNSS s.531(1); found 2026-12-07: the senior-en answer listed CrPC s.125 as a current source
            "The Code of Criminal Procedure, 1973": ("2024-07-01", "The Bharatiya Nagarik Suraksha Sanhita, 2023"),
            "The Uttar Pradesh Urban Buildings (Regulation of Letting, Rent and Eviction) Act, 1972":
                ("2021-01-11", "The Uttar Pradesh Regulation of Urban Premises Tenancy Act, 2021"),
        }
        for r in rows:
            m = r["metadata"]
            if m.get("doc_type") == "ipc_section":          # every IPC summary is marked and names its BNS section
                assert m.get("repealed_by") == "The Bharatiya Nyaya Sanhita, 2023" and "BNS" in r["content"]
            elif m.get("repealed_by"):                       # labour / UP rent summaries: text note and metadata agree
                y, mo, d = m["repealed_from"].split("-")
                assert f"Repealed from {d}-{mo}-{y}" in r["content"]


class TestPrompt:
    def test_label_comes_before_the_truncated_text(self):
        long_text = "Wrongful termination: " + "x" * (analysis.MAX_RESEARCH_CHUNK_CHARS + 200) + " [Repealed from 21-11-2025 ...]"
        state = initial_state(user_query="fired", research_results=[
            {"id": "1", "content": long_text, "metadata": IDA}])
        prompt = analysis._build_prompt(state)
        line = next(ln for ln in prompt.splitlines() if "x" * 50 in ln)
        assert line.startswith("- [Background note (Guidance: Wrongful termination — Industrial Disputes Act, 1947) "
                               "— not a statutory provision] "
                               "[REPEALED from 2025-11-21 by The Industrial Relations Code, 2020")
        assert "Repealed from 21-11-2025" not in line            # the text note itself is cut off

    def test_rule_in_system_prompt(self):
        assert "[REPEALED ...] are no longer current law" in analysis.SYSTEM_PROMPT

    def test_current_law_has_no_repeal_tag(self):
        assert analysis.source_tags({"doc_type": "statute_section", "act": "The Industrial Relations Code, 2020",
                                     "section": "70"}) == "[Industrial Relations Code, 2020 — Section 70] "
        assert analysis.source_tags({"jurisdiction": "IN-UP"}) == "[applies only in IN-UP] "

    def test_guidance_is_marked_as_background_not_law(self):
        # 2026-12-01 live run listed "Guidance: Security deposit" under applicable law
        tags = analysis.source_tags({"doc_type": "legal_guidance", "topic": "security_deposit", "jurisdiction": "IN-UP"})
        assert tags == ("[Background note (Guidance: Security deposit) — not a statutory provision] "
                        "[applies only in IN-UP] ")
        assert "never list the note itself as law" in analysis.SYSTEM_PROMPT

    def test_statute_text_is_named_with_its_act(self):
        # 2026-12-01 live run: bare "Section 70 — ..." text was attributed to the Industrial Disputes Act
        state = initial_state(user_query="fired", research_results=[{
            "id": "irc:70", "content": "Section 70 — Conditions precedent to retrenchment of workers ...",
            "metadata": {"doc_type": "statute_section", "act": "The Industrial Relations Code, 2020",
                         "section": "70", "source_url": "https://x"}}])
        prompt = analysis._build_prompt(state)
        assert "- [Industrial Relations Code, 2020 — Section 70] Section 70 — Conditions precedent" in prompt


def test_sources_label_says_repealed():
    assert source_label(IDA) == ("Guidance: Wrongful termination — Industrial Disputes Act, 1947 "
                                 "(repealed 2025-11-21; replaced by Industrial Relations Code, 2020)")


def test_crpc_summaries_name_bnss_sections_that_exist():
    """The repeal notes of the CrPC summaries point to BNSS sections present in the corpus."""
    import re
    rows = [json.loads(line) for line in
            Path("data/legal_corpus/curated_summaries.jsonl").read_text(encoding="utf-8").splitlines()]
    bnss = Path("data/legal_corpus/bnss_2023.md").read_text(encoding="utf-8")
    crpc = [r for r in rows if r["metadata"].get("act") == "The Code of Criminal Procedure, 1973"]
    assert len(crpc) == 3
    for r in crpc:
        note = r["content"].split("[Repealed from 01-07-2024")[1]
        numbers = re.findall(r"\b(\d{3})\b", note.split("Current provision")[1])
        assert numbers
        for n in numbers:
            assert f"\n## Section {n} — " in bnss, n
