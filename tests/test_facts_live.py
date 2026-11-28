"""
Facts memory with the REAL facts LLM (gpt-4o-mini) — paid, run only on purpose:
    pytest tests/test_facts_live.py -m paid -v

Multi-turn scenarios: an added fact, a correction, a Hindi follow-up, a question
with no new facts. Checks that corrections win, nothing is invented and the
previous sheet is kept. Assertions use substrings/digits from the messages, so
they don't depend on exact LLM wording.
"""
import pytest

from backend.agents.facts import facts_agent
from backend.state import initial_state

pytestmark = pytest.mark.paid


def turn(sheet, message):
    out = facts_agent(initial_state(user_query=message, case_facts=sheet))
    assert out["facts_status"] in ("updated", "unchanged"), out
    return out


def joined(out):
    return " ".join(i["text"] for i in out["case_facts"]["items"]).lower()


def test_correction_replaces_old_value():
    a = turn({}, "My client Ramesh was dismissed without notice from a factory in Kanpur after 3 years of service.")
    assert "3" in joined(a) and "kanpur" in joined(a)
    b = turn(a["case_facts"], "Correction: he actually worked there for 2 years, not 3.")
    text = joined(b)
    assert "2" in text and "3 years" not in text
    assert "kanpur" in text                                   # unrelated facts kept
    assert b["facts_changes"]


def test_added_fact_is_appended():
    a = turn({}, "Landlord in Lucknow has not returned the Rs 50,000 security deposit.")
    b = turn(a["case_facts"], "The client vacated the flat on 10 March 2026 and has the rent agreement.")
    text = joined(b)
    assert "50,000" in text or "50000" in text
    assert "march" in text or "10" in text
    assert "agreement" in text


def test_hindi_follow_up_keeps_english_facts():
    a = turn({}, "Client's cheque of Rs 2 lakh bounced, returned unpaid on 5 October 2026.")
    b = turn(a["case_facts"], "उसने 20 अक्टूबर को कानूनी नोटिस भेज दिया था।")
    text = joined(b)
    assert "2 lakh" in text or "200000" in text or "2,00,000" in text
    assert "20" in text


def test_question_without_facts_changes_nothing():
    a = turn({}, "Client was arrested in Varanasi on 1 November 2026 for alleged theft.")
    b = turn(a["case_facts"], "What is the procedure for regular bail?")
    assert b["facts_status"] == "unchanged" or joined(b) == joined(a)


def test_nothing_invented():
    a = turn({}, "Please explain the limitation period for a consumer complaint.")
    assert a["case_facts"]["items"] == [] or a["facts_status"] == "unchanged"
