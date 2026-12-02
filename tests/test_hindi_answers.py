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
