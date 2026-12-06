"""
Contradiction check and agreement review with the REAL LLM (gpt-4o-mini) — paid, run only on purpose:
    pytest tests/test_phase3_live.py -m paid -v

Fictional documents only. Assertions use quotes, refs and section numbers from the inputs or the
corpus, not LLM wording. The agreement review also uses the local corpus index (no paid search).
"""
import pytest

from backend.agents.agreement_review import review_agreement
from backend.agents.contradictions import check_contradictions, quote_key

pytestmark = pytest.mark.paid

FIR = ("FIRST INFORMATION REPORT\nDistrict: Lucknow  P.S.: Kotwali  FIR No.: 0456  Date: 14/02/2023\n"
       "Occurrence: 02/01/2023 at about 7 pm near Charbagh station.\nInformant: Priya Gupta. Accused: Rakesh Yadav.\n"
       "Details: The accused took Rs 3,00,000 in cash on the promise of a railway job and did not return it.")
NOTICE = ("LEGAL NOTICE dated 10/03/2023 on behalf of Priya Gupta to Rakesh Yadav.\n"
          "On 15/01/2023 my client paid you Rs 2,50,000 by bank transfer for a railway job. Return it within 15 days.")
FACTS = {"summary": "Money taken for a job.", "items": [
    {"category": "amounts", "text": "Client paid Rs 3,00,000 in cash to Rakesh Yadav", "source": "user"},
    {"category": "parties", "text": "Accused: Rakesh Yadav, resident of Aminabad", "source": "user"},
]}

RENT = [("rent.pdf, p.1",
         "RENT AGREEMENT\nThis agreement is made at Lucknow, Uttar Pradesh on 01/04/2025 between Shri Ram Prasad, "
         "R/o 12 Hazratganj, Lucknow (Landlord) and Smt. Sunita Verma, R/o Kanpur (Tenant).\n"
         "1. The Landlord lets the first floor of house no. 45, Gomti Nagar, Lucknow to the Tenant for residence.\n"
         "2. The monthly rent shall be Rs. 15,000/- payable on or before the 5th day of every month.\n"
         "3. This tenancy is for a period of eleven months from 01/04/2025."),
        ("rent.pdf, p.2",
         "4. Either party may terminate this agreement by giving one month's notice in writing.\n"
         "5. The Tenant shall not sublet the premises.\n"
         "6. Electricity and water charges shall be paid by the Tenant as per meter.\n"
         "Signed: Ram Prasad (Landlord)   Sunita Verma (Tenant)\nWitnesses: 1. Mohan Lal  2. Seema")]


def test_contradictions_found_with_verified_quotes():
    pages = [("FIR.pdf, p.1", FIR), ("notice.pdf, p.1", NOTICE)]
    out, dropped, usage = check_contradictions({}, FACTS, pages)
    assert usage.total > 0 and out
    texts = {**dict(pages), "": "\n".join(i["text"] for i in FACTS["items"])}
    for c in out:                                                   # every quote is really in its source
        for side in (c["a"], c["b"]):
            assert quote_key(side["quote"]) in quote_key(texts[side["ref"]])
    quoted = " ".join(c["a"]["quote"] + " " + c["b"]["quote"] for c in out)
    assert "2,50,000" in quoted                                      # amount differs (notice vs FIR/facts)
    assert any(c["topic"] in ("date", "other", "amount") for c in out)
    for c in out:
        assert not any(w in c["text"].lower() for w in ("is lying", "is correct", "is wrong", "false"))


def test_no_contradictions_in_consistent_sources():
    pages = [("FIR.pdf, p.1", FIR)]
    facts = {"summary": "x", "items": [{"category": "amounts", "text": "Rs 3,00,000 given in cash", "source": "user"}]}
    out, _, _ = check_contradictions({}, facts, pages)
    assert out == []


def test_saved_points_are_not_repeated():
    pages = [("FIR.pdf, p.1", FIR), ("notice.pdf, p.1", NOTICE)]
    first, _, _ = check_contradictions({}, FACTS, pages)
    saved = {"items": [{**c, "status": "open"} for c in first]}
    again, _, _ = check_contradictions(saved, FACTS, pages)
    have = {frozenset((quote_key(c["a"]["quote"]), quote_key(c["b"]["quote"]))) for c in first}
    assert not any(frozenset((quote_key(c["a"]["quote"]), quote_key(c["b"]["quote"]))) in have for c in again)


def test_rent_agreement_review():
    review, dropped, usage = review_agreement(RENT)
    assert "rent" in review["agreement_type"].lower() or "lease" in review["agreement_type"].lower()
    headings = " ".join(c["heading"].lower() + " " + c["summary"].lower() for c in review["clauses"])
    assert "15,000" in headings or "15000" in headings or "rent" in headings
    for c in review["clauses"]:                                     # quotes are on the cited page
        assert quote_key(c["quote"]) in quote_key(dict(RENT)[c["ref"]])
    assert any("deposit" in g["point"].lower() for g in review["not_written"])
    for p in review["provisions"]:                                  # only corpus provisions, current law
        assert p["act"] and p["excerpt"] and not p["repealed_by"]
    blob = str(review).lower()
    for word in ("unfair", "favourable", "favorable", "invalid", "illegal", "one-sided"):
        assert word not in blob
    assert all(not any(ch.isdigit() for ch in n) for n in review["outside_corpus"])
    assert usage.total > 0


def test_not_an_agreement():
    review, _, _ = review_agreement([("FIR.pdf, p.1", FIR)])
    assert review["clauses"] == [] or review["agreement_type"] == ""
