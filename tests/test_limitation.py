"""
Limitation deadlines: Schedule parsing, date arithmetic, AI suggestions (mocked), API.
OpenAI mocked — no paid calls.
Run: pytest tests/test_limitation.py -v
"""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from backend import config, limitation
from backend.agents import limitation as agent
from backend.api.limitation import next_deadline
from backend.database.models import QueryLog
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_case_files_api import files, new_case  # noqa: F401  (fixtures)


class TestSchedule:
    def test_all_articles_parsed_and_countable(self):
        arts = limitation.articles()
        assert len(arts) == 137 and set(arts) == {str(n) for n in range(1, 138)}
        assert all(a.periods and all(p.count for p in a.periods) for a in arts.values())
        a = limitation.get_article("113")
        assert a.description.startswith("Any suit for which no period")
        assert [(p.text, p.count, p.unit) for p in a.periods] == [("Three years", 3, "years")]
        assert a.time_from == "When the right to sue accrues."
        assert [p.text for p in limitation.get_article("116").periods] == ["Ninety days", "Thirty days"]
        assert limitation.get_article("0113").number == "113" and limitation.get_article("138") is None

    def test_check_sections_from_corpus(self):
        secs = limitation.check_sections()
        assert [s["section"] for s in secs][:3] == ["4", "5", "6"] and secs[-1]["section"] == "24"
        assert secs[0]["title"] == "Expiry of prescribed period when court is closed"
        assert limitation.section_title("12") == "Exclusion of time in legal proceedings"


class TestLastDate:
    @pytest.mark.parametrize("start,count,unit,last", [
        (date(2023, 3, 5), 3, "years", date(2026, 3, 5)),     # start day excluded: same date 3 years on
        (date(2024, 2, 29), 3, "years", date(2027, 2, 28)),
        (date(2026, 1, 1), 30, "days", date(2026, 1, 31)),
        (date(2026, 12, 15), 90, "days", date(2027, 3, 15)),
        (date(2026, 1, 31), 1, "months", date(2026, 2, 28)),
        (date(2026, 8, 31), 6, "months", date(2027, 2, 28)),
    ])
    def test_counts(self, start, count, unit, last):
        assert limitation.last_date(start, limitation.Period("x", count, unit)) == last

    def test_uncountable(self):
        assert limitation.last_date(date(2026, 1, 1), limitation.Period("Some time", None, "days")) is None


def mock_llm(monkeypatch, reply, seen=None):
    def create(**kw):
        if seen is not None:
            seen["system"], seen["user"] = kw["messages"][0]["content"], kw["messages"][1]["content"]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(reply)))],
                               usage=SimpleNamespace(prompt_tokens=9000, completion_tokens=100))

    class _Client:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(agent, "OpenAI", _Client)


FACTS = {"summary": "Loan not repaid.", "items": [{"category": "amounts", "text": "Rs 2 lakh lent on 10 Feb 2024"}]}
TIMELINE = {"events": [{"date": "2024-02-10", "text": "Loan of Rs 2 lakh given"},
                       {"date": "2024-08-10", "text": "Repayment due date passed"}]}


class TestSuggest:
    def test_suggestions_checked_against_schedule(self, monkeypatch):
        seen = {}
        mock_llm(monkeypatch, {"suggestions": [
            {"article": "19", "why": "Money lent.", "start_event": "E1"},
            {"article": "Article 113", "why": "Residuary.", "start_event": "E9"},
            {"article": "999", "why": "made up"},
            {"article": "19", "why": "dup"},
            {"article": "137", "why": "x"}, {"article": "21", "why": "y"},
        ], "special_law": False}, seen)
        out, special, usage = agent.suggest_articles("Suit to recover the loan", FACTS, TIMELINE)
        assert [s["article"]["number"] for s in out] == ["19", "113", "137"]
        first = out[0]
        assert first["article"]["description"] == limitation.get_article("19").description   # from the corpus
        assert first["start_event"]["text"] == "Loan of Rs 2 lakh given"
        assert out[1]["start_event"] is None                                                   # E9 doesn't exist
        assert special is False and usage.total == 9100
        assert "Art 113 |" in seen["system"] and "[E2] 2024-08-10" in seen["user"]
        assert "Suit to recover the loan" in seen["user"]

    def test_special_law_flag_and_empty(self, monkeypatch):
        mock_llm(monkeypatch, {"suggestions": [], "special_law": True})
        out, special, _ = agent.suggest_articles("Complaint for dishonour of cheque", {}, {})
        assert out == [] and special is True
        with pytest.raises(ValueError):
            agent.suggest_articles("  ", {}, {})


class TestApi:
    def test_add_list_delete_and_badge(self, files):
        case_id = new_case(files)
        h = files.headers_for("associate")
        base = f"/api/cases/{case_id}/limitation"
        assert files.get(base, headers=h).json() == {"deadlines": []}
        r = files.post(base + "/deadlines", json={"proceeding": "Appeal to the High Court", "article": "116",
                                                  "period_index": 0, "start_date": "2026-12-01",
                                                  "start_note": "Decree of the trial court"}, headers=h)
        assert r.status_code == 200, r.text
        [d] = r.json()["deadlines"]
        assert (d["article"], d["period_text"], d["last_date"]) == ("116", "Ninety days", "2027-03-01")
        r = files.post(base + "/deadlines", json={"proceeding": "Suit for the loan", "article": "19",
                                                  "start_date": "2024-02-10"}, headers=h)
        deadlines = r.json()["deadlines"]
        assert [x["last_date"] for x in deadlines] == ["2027-02-10", "2027-03-01"]               # sorted
        rows = files.get("/api/cases", headers=h).json()
        assert [c["next_deadline"] for c in rows if c["id"] == case_id] == [
            {"last_date": "2027-02-10", "article": "19"}]
        r = files.delete(f"{base}/deadlines/{deadlines[0]['id']}", headers=h)
        assert [x["article"] for x in r.json()["deadlines"]] == ["116"]
        assert files.delete(f"{base}/deadlines/nope", headers=h).status_code == 404

    def test_validation_and_privacy(self, files):
        case_id = new_case(files)
        h = files.headers_for("associate")
        url = f"/api/cases/{case_id}/limitation/deadlines"
        ok = {"proceeding": "Suit", "article": "113", "start_date": "2026-01-01"}
        assert files.post(url, json={**ok, "article": "999"}, headers=h).status_code == 422
        assert files.post(url, json={**ok, "period_index": 1}, headers=h).status_code == 422
        assert files.post(url, json={**ok, "start_date": "05/03/2026"}, headers=h).status_code == 422
        assert files.post(url, json={**ok, "proceeding": ""}, headers=h).status_code == 422
        assert files.post(url, json=ok, headers=files.headers_for("senior")).status_code == 404
        assert files.get(f"/api/cases/{case_id}/limitation", headers=files.headers_for("senior")).status_code == 404

    def test_articles_endpoint(self, files):
        body = files.get("/api/limitation/articles", headers=files.headers_for("associate")).json()
        assert len(body["articles"]) == 137 and body["check_sections"][0]["section"] == "4"
        assert body["s12_title"] == "Exclusion of time in legal proceedings" and body["s29_title"] == "Savings"

    def test_suggest_endpoint_counts_tokens(self, files, monkeypatch):
        case_id = new_case(files)
        h = files.headers_for("associate")
        files.put(f"/api/cases/{case_id}/timeline", json=TIMELINE, headers=h)
        mock_llm(monkeypatch, {"suggestions": [{"article": "19", "why": "Money lent.", "start_event": "E1"}]})
        r = files.post(f"/api/cases/{case_id}/limitation/suggest", json={"proceeding": "Suit for the loan"},
                       headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["suggestions"][0]["start_event"]["date"] == "2024-02-10" and body["special_law"] is False
        db = files.Session()
        [row] = db.query(QueryLog).all()
        assert row.legal_domain == "limitation_suggest" and row.query is None
        db.close()
        assert files.get("/api/analytics/summary", headers=h).json()["total_queries"] == 0
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1)
        assert files.post(f"/api/cases/{case_id}/limitation/suggest", json={"proceeding": "x"},
                          headers=h).status_code == 429


def test_next_deadline_skips_passed():
    case = SimpleNamespace(limitation={"deadlines": [
        {"id": "a", "proceeding": "p", "article": "19", "period_text": "Three years", "start_date": "2020-01-01",
         "last_date": "2023-01-01"},
        {"id": "b", "proceeding": "p", "article": "116", "period_text": "Ninety days", "start_date": "2026-12-01",
         "last_date": "2027-03-01"}]})
    assert next_deadline(case, today=date(2026, 12, 6)) == {"last_date": "2027-03-01", "article": "116"}
    assert next_deadline(case, today=date(2027, 3, 2)) is None
