"""
Contradiction check: quotes verified in their sources, proposals vs saved points, API.
OpenAI mocked — no paid calls.
Run: pytest tests/test_case_contradictions.py -v
"""
import json
from types import SimpleNamespace

import pytest

from backend import config
from backend.agents import contradictions as agent
from backend.agents.schemas import CaseContradictions, Contradiction
from backend.case_files import extract
from backend.database.models import QueryLog
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_case_files_api import PDF_BYTES, files, new_case, upload  # noqa: F401  (fixtures)

FACTS = {"summary": "Money taken for a job.", "items": [
    {"category": "dates", "text": "Client says the money was handed over on 5 January 2023", "source": "user"},
    {"category": "parties", "text": "Accused: Rakesh Yadav", "source": "user"},
]}
PAGES = [("FIR.pdf, p.1", "FIR No. 0456, P.S. Kotwali. Date: 14/02/2023. Occurrence: 02/01/2023.\n"
                          "Accused: Rakesh Yadav. Amount: Rs. 3,00,000."),
         ("notice.pdf, p.1", "कानूनी नोटिस — दिनांक १२.१०.२०२६। राशि ₹2,50,000 लौटाएँ। आरोपी: मुकेश यादव")]

DATE = {"topic": "date", "text": "The FIR gives the occurrence as 02/01/2023; the facts sheet gives 5 January 2023.",
        "a": {"quote": "Occurrence: 02/01/2023", "value": "02/01/2023", "ref": "FIR.pdf, p.1"},
        "b": {"quote": "handed over on 5 January 2023", "value": "5 January 2023", "ref": "F1"}}
AMOUNT = {"topic": "amount", "text": "The FIR says Rs 3,00,000; the notice says ₹2,50,000.",
          "a": {"quote": "Amount: Rs 3,00,000", "value": "Rs 3,00,000", "ref": "FIR.pdf, p.1"},   # punctuation differs
          "b": {"quote": "राशि ₹2,50,000", "value": "₹2,50,000", "ref": "notice.pdf, p.1"}}


def mock_llm(monkeypatch, items, seen=None):
    def create(**kw):
        if seen is not None:
            seen["user"] = kw["messages"][1]["content"]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"contradictions": items})))],
            usage=SimpleNamespace(prompt_tokens=300, completion_tokens=80))

    class _Client:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(agent, "OpenAI", _Client)


class TestQuoteKey:
    def test_ignores_punctuation_spacing_case_and_devanagari_digits(self):
        assert agent.quote_key("Rs. 3,00,000") == agent.quote_key("rs 300000")
        assert agent.quote_key("दिनांक १२.१०.२०२६") == agent.quote_key("दिनांक 12/10/2026")
        assert agent.quote_key("Rakesh") != agent.quote_key("Mukesh")
        assert agent.quote_key("मुकेश यादव") == "मुकेशयादव"                    # vowel signs kept
        assert agent.quote_key("मुकेश") != agent.quote_key("मकश")


class TestSameValue:
    @pytest.mark.parametrize("topic,a,b", [
        ("date", "02/01/2023", "2 January 2023"), ("other", "02.01.2023", "2nd January, 2023"),
        ("amount", "Rs 3,00,000", "₹3 lakh"), ("amount", "Rs. 300000/-", "3,00,000"), ("amount", "₹2.5 लाख", "2,50,000"),
        ("name", "Rakesh  Yadav", "rakesh yadav"),
    ])
    def test_same(self, topic, a, b):
        assert agent.same_value(topic, a, b)

    @pytest.mark.parametrize("topic,a,b", [
        ("date", "02/01/2023", "5 January 2023"), ("amount", "Rs 3,00,000", "₹2,50,000"),
        ("name", "Rakesh Yadav", "Mukesh Yadav"), ("place", "Charbagh", "Aminabad"),
        ("other", "FIR No. 456", "FIR No. 0457"),
    ])
    def test_different(self, topic, a, b):
        assert not agent.same_value(topic, a, b)


class TestCheck:
    def test_verified_pairs_kept_unfound_dropped(self, monkeypatch):
        seen = {}
        mock_llm(monkeypatch, [
            DATE, AMOUNT,
            {"topic": "name", "text": "Different accused names.",
             "a": {"quote": "Accused: Rakesh Yadav", "value": "Rakesh Yadav", "ref": "notice.pdf, p.1"},  # found on the FIR
             "b": {"quote": "आरोपी: मुकेश यादव", "value": "मुकेश यादव", "ref": "notice.pdf, p.1"}},
            {"topic": "date", "text": "Invented.", "a": {"quote": "Occurrence: 03/01/2023", "value": "03/01/2023", "ref": "FIR.pdf, p.1"},
             "b": {"quote": "5 January 2023", "value": "5 January 2023", "ref": "F1"}},   # quote not in the FIR
            {"topic": "other", "text": "Same text.", "a": {"quote": "Rakesh Yadav", "value": "Rakesh Yadav", "ref": "F2"},
             "b": {"quote": "Rakesh Yadav", "value": "Rakesh Yadav", "ref": "FIR.pdf, p.1"}},  # same
            {"topic": "other", "text": "Too short.", "a": {"quote": "3", "value": "3", "ref": "FIR.pdf, p.1"},
             "b": {"quote": "2,50,000", "value": "2,50,000", "ref": "notice.pdf, p.1"}},
            {"topic": "amount", "text": "Same amount.", "a": {"quote": "Amount: Rs. 3,00,000", "value": "Rs. 3,00,000",
             "ref": "FIR.pdf, p.1"}, "b": {"quote": "राशि ₹2,50,000", "value": "₹3 lakh", "ref": "notice.pdf, p.1"}},
            {"topic": "date", "text": "No value.", "a": {"quote": "Occurrence: 02/01/2023", "ref": "FIR.pdf, p.1"},
             "b": {"quote": "handed over on 5 January 2023", "value": "5 January 2023", "ref": "F1"}},
            {"topic": "verdict", "text": "", "a": {}, "b": {}},
            "not a dict",
        ], seen)
        out, dropped, usage = agent.check_contradictions({}, FACTS, PAGES)
        assert [c["topic"] for c in out] == ["date", "amount", "name"]
        date, amount, name = out
        assert date["a"] == {"quote": "Occurrence: 02/01/2023", "value": "02/01/2023", "source": "document",
                             "ref": "FIR.pdf, p.1"}
        assert date["b"] == {"quote": "handed over on 5 January 2023", "value": "5 January 2023", "source": "facts",
                             "ref": ""}
        assert amount["a"]["quote"] == "Amount: Rs 3,00,000"           # stored as the LLM quoted it
        assert name["a"]["ref"] == "FIR.pdf, p.1"                         # moved to where it is written
        assert all(c["status"] == "open" and c["note"] == "" and len(c["id"]) == 12 for c in out)
        assert dropped == 7 and usage.total == 380
        assert "[F1] Client says" in seen["user"] and "[notice.pdf, p.1]" in seen["user"]
        assert "Points already recorded:\n(none)" in seen["user"]

    def test_saved_points_not_proposed_again(self, monkeypatch):
        saved = {"items": [{"id": "s1", **DATE, "a": {"quote": "Occurrence: 02/01/2023", "ref": "FIR.pdf, p.1"},
                            "b": {"quote": "handed over on 5 January 2023", "source": "facts"},
                            "status": "resolved", "note": "Client confirmed 2 Jan"}]}
        seen = {}
        swapped = {**DATE, "a": DATE["b"], "b": DATE["a"]}
        mock_llm(monkeypatch, [swapped, AMOUNT, AMOUNT], seen)
        out, dropped, _ = agent.check_contradictions(saved, FACTS, PAGES)
        assert [c["topic"] for c in out] == ["amount"] and dropped == 0
        assert "The FIR gives the occurrence" in seen["user"]               # the LLM is told what is recorded

    def test_needs_two_sources_and_size_limit(self, monkeypatch):
        mock_llm(monkeypatch, [])
        with pytest.raises(ValueError):
            agent.check_contradictions({}, {}, PAGES[:1])
        assert agent.check_contradictions({}, FACTS, [])[0] == []           # facts sheet alone: two items
        monkeypatch.setattr(agent, "MAX_CONTRADICTION_CHARS", 50)
        with pytest.raises(ValueError):
            agent.check_contradictions({}, FACTS, PAGES)


class TestSchema:
    def test_open_first_dedup_invalid_dropped(self):
        side = {"quote": "x y z", "ref": "a.pdf, p.1"}
        c = CaseContradictions.model_validate({"items": [
            {"id": "1", "text": "Resolved one", "a": side, "b": side, "status": "resolved"},
            {"id": "2", "text": "Open one", "a": side, "b": side, "topic": "strong case"},
            {"id": "2", "text": "duplicate id", "a": side, "b": side},
            {"id": "3", "text": "", "a": side, "b": side},
            {"id": "4", "text": "no quote", "a": {"quote": ""}, "b": side},
        ]})
        assert [(x.id, x.topic) for x in c.items] == [("2", "other"), ("1", "other")]
        with pytest.raises(Exception):
            Contradiction.model_validate({"id": "5", "text": "t", "a": side, "b": side, "status": "decided"})


@pytest.fixture
def case_with_file(files, monkeypatch):
    def fake(data, media_type, max_pages=None):
        return [extract.PageText(1, PAGES[0][1], "text")]
    monkeypatch.setattr(extract, "extract", fake)
    case_id = new_case(files)
    h = files.headers_for("associate")
    files.put(f"/api/cases/{case_id}/facts", json=FACTS, headers=h)
    fid = upload(files, case_id, PDF_BYTES, name="FIR.pdf").json()["id"]
    return case_id, fid, h


class TestApi:
    @pytest.fixture(autouse=True)
    def no_ai_text(self, monkeypatch):
        """The document check (doc_guard) finds nothing unless a test says otherwise."""
        from backend.agents import doc_guard
        from backend.llm import Usage
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: ({"found": []}, Usage()))

    def test_text_addressed_to_an_ai_is_left_out_and_reported(self, files, case_with_file, monkeypatch):
        # a quote from such a sentence cannot be kept: quotes are checked against the cleaned page
        from backend.agents import doc_guard
        from backend.llm import Usage
        case_id, _, h = case_with_file
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: (
            {"found": [{"n": 1, "quote": "Occurrence: 02/01/2023."}]}, Usage(20, 5)))
        seen = {}
        mock_llm(monkeypatch, [DATE], seen)
        r = files.post(f"/api/cases/{case_id}/contradictions/check", json={}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["warnings"] == [{"ref": "FIR.pdf, p.1", "quote": "Occurrence: 02/01/2023"}]
        assert "02/01/2023" not in seen["user"] and doc_guard.REMOVED["en"] in seen["user"]
        assert body["proposals"] == [] and body["dropped"] == 1 and body["tokens_used"] == 405

    def test_a_failed_check_gives_no_proposal(self, files, case_with_file, monkeypatch):
        from backend.agents import doc_guard

        def down(*a, **kw):
            raise RuntimeError("API down")
        case_id, _, h = case_with_file
        monkeypatch.setattr(doc_guard, "chat_json", down)
        mock_llm(monkeypatch, [DATE])
        assert files.post(f"/api/cases/{case_id}/contradictions/check", json={}, headers=h).status_code == 502

    def test_check_is_a_proposal_save_resolve_delete(self, files, case_with_file, monkeypatch):
        case_id, fid, h = case_with_file
        url = f"/api/cases/{case_id}/contradictions"
        mock_llm(monkeypatch, [DATE])
        r = files.post(url + "/check", json={}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["files_used"] == [fid] and body["dropped"] == 0 and body["tokens_used"] == 380
        [p] = body["proposals"]
        assert files.get(url, headers=h).json() == {"items": []}                 # not saved
        saved = files.put(url, json={"items": [p]}, headers=h).json()
        assert saved["items"][0]["a"]["ref"] == "FIR.pdf, p.1"
        p = {**p, "status": "resolved", "note": "Client confirmed the FIR date"}
        assert files.put(url, json={"items": [p]}, headers=h).json()["items"][0]["note"].startswith("Client")
        assert files.get(url, headers=h).json()["items"][0]["status"] == "resolved"
        assert files.put(url, json={"items": []}, headers=h).json() == {"items": []}
        db = files.Session()
        rows = db.query(QueryLog).all()
        assert [(x.legal_domain, x.query, x.case_id) for x in rows] == [("case_contradictions", None, None)]
        db.close()
        assert files.get(f"/api/cases/{case_id}", headers=h).json()["questions"] == []
        assert files.get("/api/analytics/summary", headers=h).json()["total_queries"] == 0

    def test_validation(self, files, case_with_file):
        case_id, _, h = case_with_file
        url = f"/api/cases/{case_id}/contradictions"
        side = {"quote": "Occurrence: 02/01/2023", "ref": "FIR.pdf, p.1"}
        assert files.put(url, json={"items": [{"id": "1", "text": "", "a": side, "b": side}]},
                         headers=h).status_code == 422
        assert files.put(url, json={"items": [{"id": "1", "text": "t", "a": side}]}, headers=h).status_code == 422
        many = [{"id": str(i), "text": "t", "a": side, "b": side} for i in range(51)]
        assert files.put(url, json={"items": many}, headers=h).status_code == 409

    def test_errors_and_privacy(self, files, case_with_file, monkeypatch):
        case_id, _, h = case_with_file
        url = f"/api/cases/{case_id}/contradictions"
        other = files.headers_for("senior")
        assert files.get(url, headers=other).status_code == 404
        assert files.post(url + "/check", json={}, headers=other).status_code == 404
        assert files.put(url, json={"items": []}, headers=other).status_code == 404
        mock_llm(monkeypatch, [])
        empty = new_case(files, title="Empty")
        assert files.post(f"/api/cases/{empty}/contradictions/check", json={}, headers=h).status_code == 422
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1)
        assert files.post(url + "/check", json={}, headers=h).status_code == 200
        assert files.post(url + "/check", json={}, headers=h).status_code == 429
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 0)

        def boom(**kw):
            raise RuntimeError("down")

        class _Down:
            def __init__(self, *a, **kw):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=boom))
        monkeypatch.setattr(agent, "OpenAI", _Down)
        assert files.post(url + "/check", json={}, headers=h).status_code == 502
