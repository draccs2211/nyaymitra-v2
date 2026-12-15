"""
Hindi answers stay in Hindi: one retry when the model writes values in English.
OpenAI mocked, no paid calls. Run: pytest tests/test_hindi_answers.py -v
"""
import json

from backend.agents import analysis
from backend.agents.schemas import AnalysisLLMOutput
from backend.state import initial_state
from tests.test_agent_outputs import analysis_json, fake_openai

HINDI = dict(
    summary="मकान मालिक ने ₹50,000 की जमा राशि नहीं लौटाई।",
    applicable_law=["Section 406 IPC / धारा 316 BNS - आपराधिक न्यासभंग"],
    action_plan=["मकान मालिक को कानूनी नोटिस भेजें।"],
    evidence_needed=["किराया अनुबंध"],
    missing_facts=["फ्लैट खाली करने की तिथि"],
    uncertainties=["क्या अनुबंध में कटौती की अनुमति है?"],
    questions_for_lawyer=["क्या जमा राशि बैंक से दी गई थी?"],
    timeline="", costs="",
)
SLIPPED = {**HINDI, "questions_for_lawyer": ["Has the client sent any prior notice to the landlord?"]}


def run(monkeypatch, replies):
    calls = []

    def answer(kw):
        calls.append(kw["messages"][1]["content"])
        return replies[min(len(calls), len(replies)) - 1]
    monkeypatch.setattr(analysis, "OpenAI", fake_openai(answer))
    out = analysis.analysis_agent(initial_state(user_query="मकान मालिक जमा राशि नहीं लौटा रहा", language="hi"))
    return out, calls


def test_english_values_detected():
    found = analysis.english_values(AnalysisLLMOutput.model_validate(SLIPPED))
    assert found == ["Has the client sent any prior notice to the landlord?"]
    # Act names inside a Hindi sentence are fine
    assert analysis.english_values(AnalysisLLMOutput.model_validate(HINDI)) == []


def test_slip_triggers_one_retry_and_uses_it(monkeypatch):
    out, calls = run(monkeypatch, [json.dumps(SLIPPED), json.dumps(HINDI)])
    assert len(calls) == 2
    assert "Has the client sent any prior notice" in calls[1]          # the retry names the English line
    assert out["case_analysis"]["questions_for_lawyer"] == ["क्या जमा राशि बैंक से दी गई थी?"]


def test_no_slip_no_retry(monkeypatch):
    _, calls = run(monkeypatch, [json.dumps(HINDI)])
    assert len(calls) == 1


def test_english_answers_never_retry(monkeypatch):
    calls = []

    def answer(kw):
        calls.append(1)
        return analysis_json()
    monkeypatch.setattr(analysis, "OpenAI", fake_openai(answer))
    analysis.analysis_agent(initial_state(user_query="landlord kept deposit", language="en"))
    assert len(calls) == 1


def test_failed_retry_keeps_first_answer(monkeypatch):
    out, calls = run(monkeypatch, [json.dumps(SLIPPED), "not json"])
    assert len(calls) == 2
    assert out["case_analysis"]["questions_for_lawyer"] == ["Has the client sent any prior notice to the landlord?"]


# ─── missing facts never empty (answer eval 2026-12-06: 5/5 Hindi answers had none) ───────────

NO_FACTS = {**HINDI, "missing_facts": []}


def test_empty_missing_facts_asks_once_and_keeps_the_rest(monkeypatch):
    out, calls = run(monkeypatch, [json.dumps(NO_FACTS), json.dumps({"missing_facts": ["जमा राशि देने की तिथि"]})])
    assert len(calls) == 2 and "empty missing_facts" in calls[1]
    ca = out["case_analysis"]
    assert ca["missing_facts"] == ["जमा राशि देने की तिथि"]
    assert ca["questions_for_lawyer"] == HINDI["questions_for_lawyer"] and ca["summary"] == HINDI["summary"]
    assert "**अनुपलब्ध तथ्य**" in out["final_response"]


def test_missing_facts_present_no_extra_call(monkeypatch):
    _, calls = run(monkeypatch, [json.dumps(HINDI)])
    assert len(calls) == 1


def test_missing_facts_retry_failure_keeps_answer(monkeypatch):
    out, calls = run(monkeypatch, [json.dumps(NO_FACTS), "not json"])
    assert len(calls) == 2
    assert out["case_analysis"]["missing_facts"] == [] and out["case_analysis"]["summary"] == HINDI["summary"]


def test_missing_facts_retry_returning_nothing(monkeypatch):
    out, calls = run(monkeypatch, [json.dumps(NO_FACTS), json.dumps({"missing_facts": []})])
    assert len(calls) == 2 and out["case_analysis"]["missing_facts"] == []


def test_prompt_requires_missing_facts():
    assert "missing_facts is never empty" in analysis.SYSTEM_PROMPT and "अनुपलब्ध तथ्य" in analysis.SYSTEM_PROMPT


def run_en(monkeypatch, retry):
    calls = []

    def answer(kw):
        calls.append(kw["messages"][1]["content"])
        return json.dumps({"summary": "Deposit not returned.", "missing_facts": []} if len(calls) == 1 else retry)
    monkeypatch.setattr(analysis, "OpenAI", fake_openai(answer))
    out = analysis.analysis_agent(initial_state(user_query="deposit not returned", language="en"))
    return out["case_analysis"]["missing_facts"], calls


def test_missing_facts_retry_asks_for_the_answer_language(monkeypatch):
    # live site 2026-12-15: an English question got its missing facts in Hindi
    facts, calls = run_en(monkeypatch, {"missing_facts": ["Date the flat was vacated"]})
    assert facts == ["Date the flat was vacated"]
    assert "in English." in calls[1] and "{language}" not in calls[1]
    _, hindi_calls = run(monkeypatch, [json.dumps(NO_FACTS), json.dumps({"missing_facts": ["तिथि"]})])
    assert "in Hindi (Devanagari)." in hindi_calls[1]


def test_hindi_missing_facts_are_dropped_from_an_english_answer(monkeypatch):
    facts, _ = run_en(monkeypatch, {"missing_facts": ["मामले की तारीखें", "Amount of the deposit"]})
    assert facts == ["Amount of the deposit"]
