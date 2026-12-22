"""
Case timeline: date parsing, checking the LLM's dates against the sources, API.
OpenAI mocked — no paid calls.
Run: pytest tests/test_case_timeline.py -v
"""
import json
from types import SimpleNamespace

import pytest

from backend import config
from backend.agents import timeline
from backend.agents.schemas import CaseTimeline, TimelineEvent
from backend.case_files import extract
from backend.database.models import QueryLog
from backend.utils.dates import parse_date, valid_partial_iso, years_in
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_case_files_api import PDF_BYTES, files, new_case, upload  # noqa: F401  (fixtures)

FACTS = {"summary": "Cheque bounce.", "items": [
    {"category": "dates", "text": "Cheque returned unpaid on 5 October 2026", "source": "user"},
    {"category": "documents", "text": "Legal notice dated 12 अक्टूबर 2026", "source": "document",
     "ref": "notice.pdf, p.1"},
]}
PAGES = [("FIR.pdf, p.1", "FIR No. 123/2026, P.S. Hazratganj. Date of FIR: 06/03/2026. "
                          "Occurrence on 05.03.2026 at 21:00."),
         ("FIR.pdf, p.2", "Accused arrested on 8th March. Bail application filed.")]


def mock_llm(monkeypatch, events, seen=None):
    def create(**kw):
        if seen is not None:
            seen["user"] = kw["messages"][1]["content"]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"events": events})))],
            usage=SimpleNamespace(prompt_tokens=120, completion_tokens=60))

    class _Client:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(timeline, "OpenAI", _Client)


class TestParseDate:
    @pytest.mark.parametrize("text,iso", [
        ("05/03/2026", "2026-03-05"), ("05.03.2026", "2026-03-05"), ("5-3-2026", "2026-03-05"),
        ("05/03/26", "2026-03-05"), ("2026-03-05", "2026-03-05"),
        ("5 March 2026", "2026-03-05"), ("5th March, 2026", "2026-03-05"), ("March 5, 2026", "2026-03-05"),
        ("05-Mar-2026", "2026-03-05"), ("Dated: 05/03/2026", "2026-03-05"),
        ("12 अक्टूबर 2026", "2026-10-12"), ("१२ अक्तूबर २०२६", "2026-10-12"), ("दिनांक 01.10.2026", "2026-10-01"),
        ("March 2026", "2026-03"), ("सितम्बर 2025", "2025-09"), ("2019", "2019"),
    ])
    def test_parses(self, text, iso):
        assert parse_date(text) == iso

    @pytest.mark.parametrize("text", ["31/02/2026", "8th March", "last week", "", "13/13/2026",
                                      "two days later", "FIR 123/2026"])
    def test_rejects(self, text):
        assert parse_date(text) is None

    def test_helpers(self):
        assert valid_partial_iso("2026-03-05") and valid_partial_iso("2026-03") and valid_partial_iso("2026")
        assert not valid_partial_iso("2026-02-30") and not valid_partial_iso("05/03/2026")
        assert years_in("FIR of २०२६ and 1999; 12345") == {"2026", "1999"}


class TestSchema:
    def test_sorted_deduped_invalid_dropped(self):
        t = CaseTimeline.model_validate({"events": [
            {"date": "2026-03-06", "text": "FIR registered"},
            {"date": "2026-03", "text": "Dispute began"},
            {"date": "2026-03-06", "text": "fir registered"},       # duplicate
            {"date": "06/03/2026", "text": "bad date"},
            {"date": "2026-03-05", "text": ""},
        ]})
        assert [(e.date, e.text) for e in t.events] == [
            ("2026-03", "Dispute began"), ("2026-03-06", "FIR registered")]
        assert t.events[0].source == "lawyer" and t.events[0].uncertain is False


class TestBuildTimeline:
    def test_dates_checked_against_sources(self, monkeypatch):
        seen = {}
        mock_llm(monkeypatch, [
            {"date_text": "06/03/2026", "date": "2026-06-03", "text": "FIR registered at P.S. Hazratganj",
             "ref": "FIR.pdf, p.1"},                                   # LLM read it month-first: code wins
            {"date_text": "05.03.2026", "date": "2026-03-05", "text": "Incident near Sahu Cinema",
             "ref": "FIR.pdf, p.2"},                                   # wrong page: found on p.1
            {"date_text": "8th March", "date": "2026-03-08", "text": "Accused arrested", "ref": "FIR.pdf, p.2"},
            {"date_text": "5 October 2026", "date": "2026-10-05", "text": "Cheque returned unpaid", "ref": "F1"},
            {"date_text": "12 अक्टूबर 2026", "date": "2026-10-12", "text": "कानूनी नोटिस भेजा", "ref": "F2"},
            {"date_text": "20/11/2026", "date": "2026-11-20", "text": "Complaint filed", "ref": "FIR.pdf, p.1"},
            {"date_text": "15 days", "date": "2026-10-27", "text": "Payment due", "ref": "F2"},
        ], seen)
        out, added, dropped, usage = timeline.build_timeline({}, FACTS, PAGES)
        ev = {e["text"]: e for e in out["events"]}
        assert ev["FIR registered at P.S. Hazratganj"]["date"] == "2026-03-06"
        assert ev["Incident near Sahu Cinema"]["ref"] == "FIR.pdf, p.1"
        arrest = ev["Accused arrested"]                                  # year not written: kept, flagged
        assert arrest["date"] == "2026-03-08" and arrest["uncertain"] is True
        assert ev["Cheque returned unpaid"]["source"] == "facts" and ev["Cheque returned unpaid"]["ref"] == ""
        notice = ev["कानूनी नोटिस भेजा"]                                  # document fact keeps its ref
        assert (notice["source"], notice["ref"], notice["date"]) == ("document", "notice.pdf, p.1", "2026-10-12")
        assert "Complaint filed" not in ev and "Payment due" not in ev    # dates not in any source
        assert (added, dropped) == (5, 2) and usage.total == 180
        assert [e["date"] for e in out["events"]] == sorted(e["date"] for e in out["events"])
        assert "[FIR.pdf, p.1]" in seen["user"] and "[F2] Legal notice" in seen["user"]

    def test_existing_events_kept_and_not_duplicated(self, monkeypatch):
        old = {"events": [{"date": "2026-03-06", "text": "FIR registered", "source": "lawyer"},
                          {"date": "2026-01", "text": "Client says trouble began", "source": "lawyer"}]}
        mock_llm(monkeypatch, [
            {"date_text": "06/03/2026", "date": "2026-03-06", "text": "FIR registered", "ref": "FIR.pdf, p.1"},
            {"date_text": "05.03.2026", "date": "2026-03-05", "text": "Incident", "ref": "FIR.pdf, p.1"}])
        out, added, dropped, _ = timeline.build_timeline(old, {}, PAGES)
        assert added == 1 and dropped == 0
        kept = [e for e in out["events"] if e["source"] == "lawyer"]
        assert [e["text"] for e in kept] == ["Client says trouble began", "FIR registered"]

    def test_never_pushes_out_existing_events(self, monkeypatch):
        old = {"events": [{"date": f"2027-01-{d:02d}", "text": f"event {d}"} for d in range(1, 29)] * 1}
        old["events"] += [{"date": f"2028-{m:02d}", "text": f"later {m}"} for m in range(1, 13)]
        old["events"] += [{"date": f"20{y}", "text": f"year {y}"} for y in range(30, 90)]
        assert len(CaseTimeline.model_validate(old).events) == 100
        mock_llm(monkeypatch, [{"date_text": "05.03.2026", "date": "2026-03-05", "text": "Incident",
                                "ref": "FIR.pdf, p.1"}])
        out, added, _, _ = timeline.build_timeline(old, {}, PAGES)
        assert added == 0 and len(out["events"]) == 100

    def test_needs_sources_and_limits_text(self, monkeypatch):
        mock_llm(monkeypatch, [])
        with pytest.raises(ValueError):
            timeline.build_timeline({}, {}, [])
        with pytest.raises(ValueError):
            timeline.build_timeline({}, {}, [("big.pdf, p.1", "x" * (timeline.MAX_TIMELINE_CHARS + 1))])

    def test_bad_reply_raises(self, monkeypatch):
        def create(**kw):
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="not json"))],
                                   usage=None)

        class _Client:
            def __init__(self, *a, **kw):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
        monkeypatch.setattr(timeline, "OpenAI", _Client)
        with pytest.raises(Exception):
            timeline.build_timeline({}, FACTS, PAGES)


@pytest.fixture
def case_with_file(files, monkeypatch):
    def fake(data, media_type, max_pages=None):
        return [extract.PageText(1, PAGES[0][1], "text"), extract.PageText(2, PAGES[1][1], "ocr", 80.0)]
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
        # K2, lawyer test 2026-12-15: the timeline read file text unchecked; an event can no longer come from it
        from backend.agents import doc_guard
        from backend.llm import Usage
        case_id, _, h = case_with_file
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: (
            {"found": [{"n": 2, "quote": "Accused arrested on 8th March."}]}, Usage(20, 5)))
        seen = {}
        mock_llm(monkeypatch, [{"date_text": "8th March", "date": "2026-03-08", "text": "Accused arrested",
                                "ref": "FIR.pdf, p.2"}], seen)
        r = files.post(f"/api/cases/{case_id}/timeline/build", json={}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["warnings"] == [{"ref": "FIR.pdf, p.2", "quote": "Accused arrested on 8th March"}]
        assert "8th March" not in seen["user"] and doc_guard.REMOVED["en"] in seen["user"]
        assert all("arrested" not in e["text"] for e in body["timeline"]["events"])
        assert body["tokens_used"] == 205                 # both calls counted

    def test_a_failed_check_gives_no_proposal(self, files, case_with_file, monkeypatch):
        from backend.agents import doc_guard

        def down(*a, **kw):
            raise RuntimeError("API down")
        case_id, _, h = case_with_file
        monkeypatch.setattr(doc_guard, "chat_json", down)
        mock_llm(monkeypatch, [])
        assert files.post(f"/api/cases/{case_id}/timeline/build", json={}, headers=h).status_code == 502

    def test_facts_only_needs_no_check(self, files, case_with_file, monkeypatch):
        from backend.agents import doc_guard
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("called")))
        mock_llm(monkeypatch, [])
        case_id, _, h = case_with_file
        r = files.post(f"/api/cases/{case_id}/timeline/build", json={"file_ids": []}, headers=h)
        assert r.status_code == 200 and r.json()["warnings"] == []

    def test_build_is_a_proposal_and_tokens_count(self, files, case_with_file, monkeypatch):
        case_id, fid, h = case_with_file
        seen = {}
        mock_llm(monkeypatch, [{"date_text": "06/03/2026", "date": "2026-03-06", "text": "FIR registered",
                                "ref": "FIR.pdf, p.1"}], seen)
        r = files.post(f"/api/cases/{case_id}/timeline/build", json={}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["added"] == 1 and body["files_used"] == [fid] and body["files_skipped"] == []
        assert body["timeline"]["events"][0]["ref"] == "FIR.pdf, p.1"
        assert "[FIR.pdf, p.2]" in seen["user"]
        assert files.get(f"/api/cases/{case_id}/timeline", headers=h).json() == {"events": []}   # not saved
        r = files.put(f"/api/cases/{case_id}/timeline", json=body["timeline"], headers=h)
        assert r.status_code == 200
        assert files.get(f"/api/cases/{case_id}/timeline", headers=h).json() == body["timeline"]
        db = files.Session()
        [row] = db.query(QueryLog).all()
        assert row.legal_domain == "case_timeline" and row.case_id is None and row.query is None
        db.close()
        assert files.get(f"/api/cases/{case_id}", headers=h).json()["questions"] == []
        assert files.get("/api/analytics/summary", headers=h).json()["total_queries"] == 0

    def test_lawyer_edits(self, files, case_with_file):
        case_id, _, h = case_with_file
        url = f"/api/cases/{case_id}/timeline"
        ok = {"events": [{"date": "2026-03-06", "text": "FIR registered"},
                         {"date": "2026-02", "text": "Loan given", "source": "lawyer"}]}
        saved = files.put(url, json=ok, headers=h).json()
        assert [e["date"] for e in saved["events"]] == ["2026-02", "2026-03-06"]
        assert files.put(url, json={"events": [{"date": "06/03/2026", "text": "x"}]}, headers=h).status_code == 422
        assert files.put(url, json={"events": [{"date": "2026-03-06", "text": ""}]}, headers=h).status_code == 422
        assert files.put(url, json={"events": []}, headers=h).json() == {"events": []}

    def test_only_selected_files_and_size_limit(self, files, case_with_file, monkeypatch):
        case_id, fid, h = case_with_file
        mock_llm(monkeypatch, [])
        r = files.post(f"/api/cases/{case_id}/timeline/build", json={"file_ids": []}, headers=h).json()
        assert r["files_used"] == []                                    # facts only
        monkeypatch.setattr(timeline, "MAX_TIMELINE_CHARS", 20)
        r = files.post(f"/api/cases/{case_id}/timeline/build", json={}, headers=h).json()
        assert r["files_used"] == [] and r["files_skipped"] == [fid]

    def test_errors_and_privacy(self, files, case_with_file, monkeypatch):
        case_id, _, h = case_with_file
        url = f"/api/cases/{case_id}/timeline"
        other = files.headers_for("senior")
        assert files.get(url, headers=other).status_code == 404
        assert files.post(url + "/build", json={}, headers=other).status_code == 404
        assert files.put(url, json={"events": []}, headers=other).status_code == 404
        empty = new_case(files, title="Empty")
        mock_llm(monkeypatch, [])
        assert files.post(f"/api/cases/{empty}/timeline/build", json={}, headers=h).status_code == 422
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1)
        assert files.post(url + "/build", json={}, headers=h).status_code == 200
        assert files.post(url + "/build", json={}, headers=h).status_code == 429
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 0)

        def boom(**kw):
            raise RuntimeError("down")

        class _Down:
            def __init__(self, *a, **kw):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=boom))
        monkeypatch.setattr(timeline, "OpenAI", _Down)
        assert files.post(url + "/build", json={}, headers=h).status_code == 502


def test_event_model_rejects_bad_dates():
    with pytest.raises(Exception):
        TimelineEvent(date="2026-13", text="x")
