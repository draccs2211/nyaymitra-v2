"""
Facts agent (memory across messages) — OpenAI mocked, no paid calls.
Run: pytest tests/test_facts.py -v
"""
import json

import pytest

from backend.agents import facts
from backend.agents.schemas import MAX_FACT_CHARS, MAX_FACT_ITEMS, CaseFacts
from backend.state import initial_state
from tests.test_agent_outputs import fake_openai

SHEET = {
    "summary": "Worker dismissed from a Lucknow factory without notice.",
    "items": [
        {"category": "parties", "text": "Client Ramesh, factory worker", "source": "user"},
        {"category": "dates", "text": "Worked 3 years", "source": "user"},
        {"category": "place", "text": "Factory in Lucknow", "source": "lawyer"},
    ],
}


def run(monkeypatch, reply, *, query="Correction: he worked 2 years", sheet=SHEET):
    seen = {}

    def answer(kw):
        seen["user"] = kw["messages"][1]["content"]
        return reply if isinstance(reply, str) else json.dumps(reply)
    monkeypatch.setattr(facts, "OpenAI", fake_openai(answer))
    out = facts.facts_agent(initial_state(user_query=query, case_facts=sheet))
    return out, seen


def test_correction_replaces_item(monkeypatch):
    corrected = {**SHEET, "items": [SHEET["items"][0], {"category": "dates", "text": "Worked 2 years"},
                                     SHEET["items"][2]],
                 "changes": ["Service corrected to 2 years (was 3)"]}
    out, seen = run(monkeypatch, corrected)
    texts = [i["text"] for i in out["case_facts"]["items"]]
    assert "Worked 2 years" in texts and "Worked 3 years" not in texts
    assert out["facts_status"] == "updated"
    assert out["facts_changes"] == ["Service corrected to 2 years (was 3)"]
    # the LLM sees the previous sheet and the newest message
    assert "Worked 3 years" in seen["user"] and "Correction: he worked 2 years" in seen["user"]


def test_first_message_builds_sheet(monkeypatch):
    reply = {"summary": "Deposit not returned by landlord.",
             "items": [{"category": "amounts", "text": "Deposit Rs 50,000"}], "changes": ["Added deposit"]}
    out, _ = run(monkeypatch, reply, query="Landlord kept my Rs 50,000 deposit", sheet={})
    assert out["case_facts"]["items"] == [{"category": "amounts", "text": "Deposit Rs 50,000", "source": "user"}]
    assert out["facts_status"] == "updated"


def test_llm_failure_keeps_previous_sheet(monkeypatch):
    out, _ = run(monkeypatch, "not json")
    assert out["facts_status"] == "unavailable"
    assert out["case_facts"] == CaseFacts.model_validate(SHEET).model_dump()
    assert "tokens_used" not in out


def test_silent_drop_is_rejected(monkeypatch):
    # Items vanish with no explained change → bad merge, keep the old sheet
    out, _ = run(monkeypatch, {"summary": "x", "items": [SHEET["items"][0]], "changes": []})
    assert len(out["case_facts"]["items"]) == 3
    assert out["facts_status"] == "unchanged" and out["facts_changes"] == []


def test_no_new_facts_is_unchanged(monkeypatch):
    out, _ = run(monkeypatch, {**SHEET, "changes": []}, query="What is the limitation period?")
    assert out["facts_status"] == "unchanged"
    assert out["facts_changes"] == []


def test_lawyer_source_restored(monkeypatch):
    reply = {**SHEET, "items": [{**i, "source": "user"} for i in SHEET["items"]]
             + [{"category": "documents", "text": "Has appointment letter"}], "changes": ["Added letter"]}
    out, _ = run(monkeypatch, reply, query="He has his appointment letter")
    by_text = {i["text"]: i["source"] for i in out["case_facts"]["items"]}
    assert by_text["Factory in Lucknow"] == "lawyer"
    assert by_text["Has appointment letter"] == "user"


def test_sheet_validation_caps_and_cleans():
    raw = {"summary": "s " * 1000,
           "items": [{"category": "Weird", "text": "x" * 1000}, {"text": ""}, {"text": "dup"}, {"text": "DUP"}]
           + [{"text": f"fact {n}"} for n in range(100)]}
    sheet = CaseFacts.model_validate(raw)
    assert len(sheet.items) == MAX_FACT_ITEMS
    assert sheet.items[0].category == "other" and len(sheet.items[0].text) == MAX_FACT_CHARS
    assert [i.text for i in sheet.items].count("dup") == 1 and "DUP" not in [i.text for i in sheet.items]
    assert len(sheet.summary) <= 600


def test_format_facts():
    text = facts.format_facts(SHEET)
    assert text.startswith("Known facts of the matter:")
    assert "- [place] Factory in Lucknow (entered by lawyer)" in text
    assert facts.format_facts({}) == ""


class TestFactsInPipeline:

    @pytest.mark.asyncio
    async def test_sheet_reaches_orchestrator_and_analysis(self, monkeypatch):
        from backend.agents import analysis, orchestrator, research
        from backend.pipeline import run_pipeline
        from tests.test_agent_outputs import analysis_json

        prompts = {}

        def spy(name, reply):
            def answer(kw):
                prompts[name] = kw["messages"][-1]["content"]
                return reply
            return fake_openai(answer)

        updated = {**SHEET, "items": SHEET["items"] + [{"category": "documents", "text": "Has appointment letter"}],
                   "changes": ["Added appointment letter"]}
        monkeypatch.setattr(facts, "OpenAI", spy("facts", json.dumps(updated)))
        monkeypatch.setattr(orchestrator, "OpenAI", spy("orchestrator", json.dumps(
            {"legal_domain": "labour", "requested_actions": ["research"], "language": "en"})))
        monkeypatch.setattr(analysis, "OpenAI", spy("analysis", analysis_json()))
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: [
            {"id": "a:1", "content": "Retrenchment compensation", "metadata": {"domain": "labour"}}])

        r = await run_pipeline("He has his appointment letter", "s", "u", case_facts=SHEET)
        assert r["facts_status"] == "updated"
        assert r["facts_changes"] == ["Added appointment letter"]
        assert len(r["case_facts"]["items"]) == 4
        # orchestrator saw the sheet as it was; analysis sees the updated one
        assert "Worked 3 years" in prompts["orchestrator"]
        assert "Has appointment letter" not in prompts["orchestrator"]
        assert "Has appointment letter" in prompts["analysis"]
        assert "Do not list them as missing facts" in prompts["analysis"]

    @pytest.mark.asyncio
    async def test_facts_failure_does_not_stop_pipeline(self, monkeypatch):
        from backend.agents import analysis, orchestrator, research
        from backend.pipeline import run_pipeline
        from tests.test_agent_outputs import analysis_json

        # facts OpenAI stays blocked by conftest -> agent fails safe
        monkeypatch.setattr(orchestrator, "OpenAI", fake_openai(json.dumps(
            {"legal_domain": "labour", "requested_actions": ["research"], "language": "en"})))
        monkeypatch.setattr(analysis, "OpenAI", fake_openai(analysis_json()))
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: [])
        r = await run_pipeline("fired without notice", "s", "u", case_facts=SHEET)
        assert r["facts_status"] == "unavailable"
        assert r["case_facts"] == CaseFacts.model_validate(SHEET).model_dump()
        assert r["case_analysis"]
