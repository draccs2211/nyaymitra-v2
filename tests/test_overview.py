"""
"What do we know so far?" is answered from the matter's own records, not by legal research
(live site 2026-12-15: it came back with unrelated Evidence Act sections).
No paid APIs. Run: pytest tests/test_overview.py -v
"""
import json

import pytest

from backend.agents import overview
from backend.agents.schemas import ClassificationLLMOutput
from backend.database.models import Case
from backend.pipeline import route_after_orchestrator, run_pipeline
from backend.state import initial_state
from tests.test_agent_outputs import analysis_json, fake_openai
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_case_files_api import PDF_BYTES, files, new_case, upload  # noqa: F401  (fixtures)

FACTS = {"summary": "Daughter claims a share in ancestral property.", "items": [
    {"category": "parties", "text": "Client Sita Devi, daughter of late Ram Lal", "source": "user"},
    {"category": "dates", "text": "Father died on 4 May 2019", "source": "document", "ref": "death.pdf, p.1"},
    {"category": "client_goal", "text": "Wants her share in the house", "source": "lawyer"}]}


class TestRouting:
    def test_only_a_pure_recap_skips_research(self):
        def route(actions, **kw):
            return route_after_orchestrator(initial_state(requested_actions=actions, **kw))
        assert route(["case_summary"]) == "overview"
        assert route(["case_summary", "research"]) == "research"
        assert route(["research"]) == "research"
        assert route(["case_summary"], is_emergency=True) == "research"     # the alert must be shown

    def test_schema_accepts_the_action(self):
        assert ClassificationLLMOutput(requested_actions=["case_summary"]).requested_actions == ["case_summary"]


class TestOverview:
    def test_facts_grouped_with_their_refs(self):
        out = overview.overview_agent(initial_state(case_facts=FACTS))
        text = out["final_response"]
        assert text.startswith("**What we know so far**\nDaughter claims a share in ancestral property.")
        assert "**Dates**\n- Father died on 4 May 2019 (death.pdf, p.1)" in text
        assert text.index("**Parties**") < text.index("**Dates**") < text.index("**Client wants**")
        assert out["verified_sources"] == ["Facts sheet of this matter"]
        assert out["human_approval_needed"] is False and out["approval_status"] == "not_required"

    def test_nothing_recorded_says_so(self):
        out = overview.overview_agent(initial_state())
        assert out["final_response"].startswith("Nothing is recorded for this matter yet.")
        assert "select its case" in out["final_response"] and out["verified_sources"] == []

    def test_hindi(self):
        text = overview.overview_agent(initial_state(case_facts=FACTS, language="hi"))["final_response"]
        assert "**अब तक की जानकारी**" in text and "**पक्षकार**" in text

    def test_same_texts_in_both_languages(self):
        en, hi = overview.TEXTS["en"], overview.TEXTS["hi"]
        assert en.keys() == hi.keys() and en["facts"].keys() == hi["facts"].keys()

    def test_saved_case_files_timeline_and_deadlines(self, files, monkeypatch):  # noqa: F811
        monkeypatch.setattr(overview, "CASE_DB_FACTORY", files.Session)
        case_id = new_case(files)
        upload(files, case_id, PDF_BYTES, name="will.pdf")
        db = files.Session()
        case = db.get(Case, case_id)
        case.timeline = {"events": [{"date": "2019-05-04", "text": "Father died"}]}
        case.limitation = {"deadlines": [{"id": "1", "proceeding": "Suit for partition", "article": "113",
                                          "period_text": "Three years", "start_date": "2025-01-01",
                                          "last_date": "2028-01-01"}]}
        db.commit()
        db.close()
        out = overview.overview_agent(initial_state(case_id=case_id, user_id=files.ids["associate"]))
        text = out["final_response"]
        assert "**Files on this case**\n- will.pdf: " in text
        assert "04-05-2019: Father died" in text
        assert "Suit for partition: last date 01-01-2028 (Limitation Act, Article 113)" in text
        assert "Add to facts" in text                                  # files but an empty facts sheet
        # another user's case is never shown
        other = overview.overview_agent(initial_state(case_id=case_id, user_id="someone-else"))
        assert "will.pdf" not in other["final_response"]


@pytest.mark.asyncio
async def test_pipeline_recap_runs_no_search_and_no_analysis(monkeypatch):
    from backend.agents import analysis, orchestrator, research
    monkeypatch.setattr(orchestrator, "OpenAI", fake_openai(json.dumps(
        {"legal_domain": "family", "requested_actions": ["case_summary"], "language": "en"})))
    monkeypatch.setattr(analysis, "OpenAI", fake_openai(analysis_json()))

    def no_search(*a, **kw):
        raise AssertionError("a recap must not search the law")
    monkeypatch.setattr(research.hybrid_rag, "search", no_search)
    r = await run_pipeline("what we know till now", "s", "u", case_facts=FACTS)
    assert "Father died on 4 May 2019" in r["final_response"]
    assert "Disclaimer" not in r["final_response"] and r["research_results"] == []
    assert r["approval_status"] == "not_required"
