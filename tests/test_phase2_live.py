"""
Case timeline, sections in a file and limitation suggestions with the REAL LLM (gpt-4o-mini) —
paid, run only on purpose:
    pytest tests/test_phase2_live.py -m paid -v

Fictional documents only. Assertions use dates, numbers and Article numbers from the inputs or
the corpus, not LLM wording.
"""
import pytest

from backend.agents.limitation import suggest_articles
from backend.agents.timeline import build_timeline
from backend.case_files.provisions import provisions_in_document

pytestmark = pytest.mark.paid

FIR = ("FIRST INFORMATION REPORT\nDistrict: Lucknow  P.S.: Kotwali  FIR No.: 0456  Date: 14/02/2023\n"
       "Acts and Sections: Indian Penal Code 1860 - 420, 406, 506\n"
       "Occurrence: 02/01/2023. Informant: Priya Gupta. Accused: Rakesh Yadav.\n"
       "Details: The accused took Rs 3,00,000 on the promise of a job and did not return it.")
NOTICE = ("कानूनी नोटिस\nदिनांक: 12 अक्टूबर 2026\nआपके द्वारा दिया गया चेक संख्या 004512, राशि ₹2,00,000, "
          "दिनांक 01.10.2026 को बैंक द्वारा लौटा दिया गया। आरोपी को 8 सितम्बर को राशि उधार दी गई थी।")


def test_timeline_dates_come_from_the_documents():
    out, added, dropped, _ = build_timeline({}, {}, [("FIR.pdf, p.1", FIR), ("notice.pdf, p.1", NOTICE)])
    dates = {e["date"] for e in out["events"]}
    assert {"2023-02-14", "2023-01-02"} <= dates                  # day-first, from the FIR
    assert "2026-10-12" in dates and "2026-10-01" in dates           # Hindi month, dotted date
    assert not any(d.startswith("2023-14") or d == "2023-02-01" for d in dates)
    assert all(e["ref"] in ("FIR.pdf, p.1", "notice.pdf, p.1") for e in out["events"])
    sept = [e for e in out["events"] if e["date"].endswith("-09-08")]
    assert all(e["uncertain"] for e in sept)                         # year not written next to it
    assert added == len(out["events"])


def test_timeline_keeps_existing_and_adds_only_new():
    old = {"events": [{"date": "2023-02-14", "text": "FIR registered at P.S. Kotwali", "source": "lawyer"}]}
    out, added, _, _ = build_timeline(old, {}, [("FIR.pdf, p.1", FIR)])
    assert old["events"][0]["text"] in [e["text"] for e in out["events"] if e["source"] == "lawyer"]
    assert sum(1 for e in out["events"] if e["date"] == "2023-02-14") <= 2   # at most a reworded duplicate
    assert added >= 1


def test_sections_in_fir_with_bns_counterparts():
    items, dropped, _ = provisions_in_document([("FIR.pdf, p.1", FIR)])
    by = {i["section"]: i for i in items}
    assert {"420", "406", "506"} <= set(by)
    assert by["420"]["ipc"]["bns"][0]["section"] == "318"
    assert all(i["ref"] == "FIR.pdf, p.1" for i in items)
    assert "302" not in by                                           # nothing added


def test_no_sections_in_a_notice_without_any():
    items, _, _ = provisions_in_document([("letter.pdf, p.1", "Dear Sir, please return my books by Monday.")])
    assert items == []


def test_limitation_suggestions_are_schedule_articles():
    timeline = {"events": [{"date": "2024-02-10", "text": "Loan of Rs 2 lakh given to Amit, repayable on demand"},
                           {"date": "2024-08-10", "text": "Client demanded repayment in writing"}]}
    out, special, usage = suggest_articles("Suit to recover money lent", {}, timeline)
    numbers = [s["article"]["number"] for s in out]
    assert 1 <= len(numbers) <= 3
    assert "19" in numbers or "21" in numbers or "113" in numbers    # money lent / residuary
    for s in out:
        assert "time-barred" not in s["why"].lower() and "within limitation" not in s["why"].lower()
    assert usage.total > 0


def test_limitation_special_law_flag_for_cheque_complaint():
    out, special, _ = suggest_articles("Criminal complaint for dishonour of cheque", {}, {})
    assert special is True
