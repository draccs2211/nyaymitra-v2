"""
Answer language follows the script the user wrote in (answer eval 2026-12-06: a Roman Hinglish
question was answered in Hindi). OpenAI mocked, no paid calls.
Run: pytest tests/test_answer_language.py -v
"""
import json

import pytest

from backend.agents import orchestrator
from tests.test_agent_outputs import fake_openai
from tests.test_pipeline import make_state


@pytest.mark.parametrize("query,detected,expected", [
    ("Lucknow mein client ne flat khali kar diya, landlord deposit wapas nahi kar raha", "hi", "hinglish"),
    ("Lucknow mein client ne flat khali kar diya", "hinglish", "hinglish"),
    ("मकान मालिक जमा राशि नहीं लौटा रहा, क्या करें?", "hi", "hi"),
    ("मकान मालिक जमा राशि नहीं लौटा रहा", "hinglish", "hi"),          # Devanagari text is Hindi
    ("मुवक्किल पर BNSS 482 के तहत क्या राहत है?", "en", "hi"),       # Act name in Latin, rest Devanagari
    ("What does the word जमानत mean in bail law?", "en", "en"),          # one Hindi word in English
    ("Landlord kept the deposit", "en", "en"),
    ("", "hi", "hi"),
])
def test_script_language(query, detected, expected):
    assert orchestrator.script_language(query, detected) == expected


def test_orchestrator_applies_the_script_check(monkeypatch):
    reply = json.dumps({"legal_domain": "property", "requested_actions": ["research"], "language": "hi",
                        "search_query_en": "security deposit refund", "urgency": "low"})
    monkeypatch.setattr(orchestrator, "OpenAI", fake_openai(reply))
    out = orchestrator.orchestrator_agent(make_state(user_query="landlord deposit wapas nahi kar raha"))
    assert out["language"] == "hinglish"


def test_prompt_defines_the_languages():
    assert "hinglish: Hindi or Hindi-English mix written in Roman letters" in orchestrator.CLASSIFICATION_PROMPT
