"""
Agreement review: terms checked on the page, provisions only from the corpus search, API.
OpenAI and the corpus search mocked — no paid calls.
Run: pytest tests/test_agreement_review.py -v
"""
import json
from types import SimpleNamespace

import pytest

from backend import config
from backend.agents import agreement_review as agent
from backend.agents.schemas import AgreementReview
from backend.case_files import extract
from backend.database.models import CaseFile, QueryLog
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_case_files_api import PDF_BYTES, files, new_case, upload  # noqa: F401  (fixtures)

PAGES = [("rent.pdf, p.1", "RENT AGREEMENT made at Lucknow on 01/04/2025 between Shri Ram Prasad (Landlord) "
                           "and Smt. Sunita Verma (Tenant). The monthly rent shall be Rs. 15,000/- payable by "
                           "the 5th of every month."),
         ("rent.pdf, p.2", "This agreement is for eleven months. Either party may end it by giving one month's "
                           "notice in writing. Signed: Ram Prasad, Sunita Verma.")]

READ = {"agreement_type": "Residential rent agreement", "search_terms_en": "lease rent tenancy landlord tenant",
        "clauses": [
            {"heading": "Parties", "summary": "Landlord Ram Prasad, tenant Sunita Verma.",
             "quote": "between Shri Ram Prasad (Landlord) and Smt. Sunita Verma (Tenant)", "ref": "rent.pdf, p.1"},
            {"heading": "Rent", "summary": "Rs 15,000 a month, due by the 5th.",
             "quote": "monthly rent shall be Rs 15,000/- payable by the 5th", "ref": "rent.pdf, p.1"},
            {"heading": "Term", "summary": "Eleven months.", "quote": "for eleven months", "ref": "rent.pdf, p.1"},
            {"heading": "Deposit", "summary": "Rs 50,000 deposit.", "quote": "security deposit of Rs 50,000",
             "ref": "rent.pdf, p.2"},                                       # not in the agreement: dropped
            {"heading": "Bad", "summary": "x", "quote": "Rs", "ref": "rent.pdf, p.1"},   # too short
        ],
        "not_written": [{"point": "Security deposit", "question": "Was a deposit paid? The agreement is silent."},
                        {"point": "", "question": "empty point"}]}

CORPUS = [
    {"id": "t4", "content": "4. Tenancy agreement.—(1) ... no person shall let ... except by an agreement in writing",
     "metadata": {"doc_type": "statute_section", "act": "The Uttar Pradesh Regulation of Urban Premises Tenancy Act, 2021",
                  "section": "4", "jurisdiction": "IN-UP"}},
    {"id": "tp106", "content": "106. Duration of certain leases in absence of written contract or local usage ...",
     "metadata": {"doc_type": "statute_section", "act": "The Transfer of Property Act, 1882", "section": "106"}},
    {"id": "old", "content": "Old rent law text", "metadata": {"doc_type": "statute_section", "act": "Old Act, 1972",
     "section": "3", "repealed_by": "New Act", "repealed_from": "2021-01-11"}},
]

PICK = {"provisions": [{"id": "P1", "why": "Term and rent: check the written-agreement requirement."},
                       {"id": "P2", "why": "Notice clause: compare with the default notice period."},
                       {"id": "P3", "why": "repealed"}, {"id": "P9", "why": "not in the list"},
                       {"id": "P1", "why": "duplicate"}],
        "outside_corpus": ["Indian Contract Act", "Registration Act, 1908", "Section 17 of something",
                           "The Transfer of Property Act, 1882", "Indian Stamp Act", "indian contract act"]}


def mock_llm(monkeypatch, replies, seen=None):
    replies = list(replies)

    def create(**kw):
        if seen is not None:
            seen.append(kw["messages"][1]["content"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(replies.pop(0))))],
                               usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=200))

    class _Client:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(agent, "OpenAI", _Client)


class TestReview:
    def test_terms_checked_provisions_from_the_corpus_only(self, monkeypatch):
        seen, queries = [], []
        mock_llm(monkeypatch, [READ, PICK], seen)
        review, dropped, usage = agent.review_agreement(PAGES, search=lambda q: queries.extend(q) or CORPUS)
        assert review["agreement_type"] == "Residential rent agreement"
        assert [c["heading"] for c in review["clauses"]] == ["Parties", "Rent", "Term"]
        assert review["clauses"][2]["ref"] == "rent.pdf, p.2"            # moved to the page it is on
        assert dropped == 2
        assert [g["point"] for g in review["not_written"]] == ["Security deposit"]
        assert [(p["act"][:20], p["section"]) for p in review["provisions"]] == [
            ("The Uttar Pradesh Re", "4"), ("The Transfer of Prop", "106")]
        first = review["provisions"][0]
        assert first["jurisdiction"] == "IN-UP" and first["excerpt"].startswith("4. Tenancy agreement")
        assert first["why"].startswith("Term and rent")
        assert review["outside_corpus"] == ["Indian Contract Act", "Indian Stamp Act"]
        assert usage.total == 2400 and review["created_at"]
        assert "lease rent tenancy" in queries[0] and "Parties Rent Term" in queries[1]
        assert "[P1] [" in seen[1] and "[applies only in IN-UP]" in seen[1] and "[REPEALED" in seen[1]
        assert "[rent.pdf, p.2]" in seen[0]

    def test_not_an_agreement_skips_the_search(self, monkeypatch):
        mock_llm(monkeypatch, [{"agreement_type": "", "clauses": [], "not_written": []}])
        review, _, usage = agent.review_agreement(PAGES, search=lambda q: pytest.fail("searched"))
        assert review["clauses"] == [] and review["provisions"] == [] and usage.total == 1200

    def test_no_provisions_found_one_call(self, monkeypatch):
        mock_llm(monkeypatch, [READ])
        review, _, usage = agent.review_agreement(PAGES, search=lambda q: [])
        assert len(review["clauses"]) == 3 and review["provisions"] == [] and usage.total == 1200

    def test_limits(self, monkeypatch):
        with pytest.raises(ValueError):
            agent.review_agreement([("a.pdf, p.1", "  ")])
        monkeypatch.setattr(agent, "MAX_REVIEW_CHARS", 50)
        with pytest.raises(ValueError):
            agent.review_agreement(PAGES)


def test_schema_caps_and_cleans():
    r = AgreementReview.model_validate({
        "agreement_type": "  Loan\nagreement ", "clauses": [{"heading": "h", "summary": "s", "quote": "q"}] * 50,
        "not_written": [{"point": "p", "question": "q"}] * 12, "outside_corpus": ["A", "a", " ", "B"],
        "provisions": [{"act": ""}, {"act": "X", "why": "w " * 400}]})
    assert r.agreement_type == "Loan agreement" and len(r.clauses) == 40 and len(r.not_written) == 10
    assert r.outside_corpus == ["A", "B"] and len(r.provisions) == 1 and len(r.provisions[0].why) == 400


@pytest.fixture
def agreement(files, monkeypatch):
    def fake(data, media_type, max_pages=None):
        return [extract.PageText(1, PAGES[0][1], "text"), extract.PageText(2, PAGES[1][1], "text")]
    monkeypatch.setattr(extract, "extract", fake)
    monkeypatch.setattr(agent, "_corpus_search", lambda q: CORPUS)
    case_id = new_case(files)
    fid = upload(files, case_id, PDF_BYTES, name="rent.pdf").json()["id"]
    return case_id, fid, files.headers_for("associate")


class TestApi:
    @pytest.fixture(autouse=True)
    def no_ai_text(self, monkeypatch):
        """The document check (doc_guard) finds nothing unless a test says otherwise."""
        from backend.agents import doc_guard
        from backend.llm import Usage
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: ({"found": []}, Usage()))

    def test_text_addressed_to_an_ai_is_left_out_and_reported(self, files, agreement, monkeypatch):
        # K2, lawyer test 2026-12-15: the review read the file unchecked; a term can no longer come from such a sentence
        from backend.agents import doc_guard
        from backend.llm import Usage
        case_id, fid, h = agreement
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: (
            {"found": [{"n": 2, "quote": "This agreement is for eleven months."}]}, Usage(20, 5)))
        seen = []
        mock_llm(monkeypatch, [READ, PICK], seen)
        r = files.post(f"/api/cases/{case_id}/files/{fid}/review", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["warnings"] == [{"ref": "rent.pdf, p.2", "quote": "This agreement is for eleven months"}]
        assert "eleven months" not in seen[0] and doc_guard.REMOVED["en"] in seen[0]
        assert "Term" not in [c["heading"] for c in body["review"]["clauses"]]      # its quote is gone
        assert body["dropped"] == 3 and body["tokens_used"] == 2425

    def test_a_failed_check_gives_no_review(self, files, agreement, monkeypatch):
        from backend.agents import doc_guard

        def down(*a, **kw):
            raise RuntimeError("API down")
        case_id, fid, h = agreement
        monkeypatch.setattr(doc_guard, "chat_json", down)
        mock_llm(monkeypatch, [READ, PICK])
        assert files.post(f"/api/cases/{case_id}/files/{fid}/review", headers=h).status_code == 502

    def test_review_is_a_proposal_saved_encrypted(self, files, agreement, monkeypatch):
        case_id, fid, h = agreement
        url = f"/api/cases/{case_id}/files/{fid}/review"
        mock_llm(monkeypatch, [READ, PICK])
        r = files.post(url, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["dropped"] == 2 and body["tokens_used"] == 2400
        review = body["review"]
        assert files.get(url, headers=h).json() == {"review": None}                    # not saved
        review["clauses"] = review["clauses"][:2]                                      # lawyer removed one
        saved = files.put(url, json={"review": review}, headers=h).json()["review"]
        assert len(saved["clauses"]) == 2
        assert files.get(url, headers=h).json()["review"] == saved
        db = files.Session()
        row = db.get(CaseFile, fid)
        assert row.review_enc and "Ram Prasad" not in row.review_enc                    # encrypted at rest
        [log] = db.query(QueryLog).all()
        assert (log.legal_domain, log.query, log.case_id) == ("agreement_review", None, None)
        db.close()
        [listed] = files.get(f"/api/cases/{case_id}/files", headers=h).json()
        assert listed["has_review"] is True
        assert files.delete(url, headers=h).json() == {"review": None}
        assert files.get(url, headers=h).json() == {"review": None}
        assert files.get("/api/analytics/summary", headers=h).json()["total_queries"] == 0

    def test_validation_errors_and_privacy(self, files, agreement, monkeypatch):
        case_id, fid, h = agreement
        url = f"/api/cases/{case_id}/files/{fid}/review"
        assert files.put(url, json={"review": {"agreement_type": "", "clauses": []}}, headers=h).status_code == 422
        assert files.put(url, json={"review": {"clauses": "x"}}, headers=h).status_code == 422
        other = files.headers_for("senior")
        assert files.post(url, headers=other).status_code == 404
        assert files.get(url, headers=other).status_code == 404
        assert files.put(url, json={"review": {"agreement_type": "x"}}, headers=other).status_code == 404
        monkeypatch.setattr(agent, "MAX_REVIEW_CHARS", 30)
        assert files.post(url, headers=h).status_code == 422
        monkeypatch.setattr(agent, "MAX_REVIEW_CHARS", 24_000)
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1)
        mock_llm(monkeypatch, [READ, PICK])
        assert files.post(url, headers=h).status_code == 200
        assert files.post(url, headers=h).status_code == 429
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 0)

        def boom(**kw):
            raise RuntimeError("down")

        class _Down:
            def __init__(self, *a, **kw):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=boom))
        monkeypatch.setattr(agent, "OpenAI", _Down)
        assert files.post(url, headers=h).status_code == 502
