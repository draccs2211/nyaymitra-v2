"""
Case files, step 4: facts from an uploaded document ("add to facts").
OpenAI mocked — no paid calls.
Run: pytest tests/test_document_facts.py -v
"""
import json
from types import SimpleNamespace

import pytest

from backend import config
from backend.agents import facts
from backend.agents.schemas import CaseFacts
from backend.case_files import extract
from backend.database.models import QueryLog
from backend.state import initial_state
from tests.test_case_files_api import PDF_BYTES, files, new_case, upload  # noqa: F401  (fixtures)

SHEET = {
    "summary": "Assault complaint by Ramesh.",
    "items": [
        {"category": "parties", "text": "Client Ramesh Kumar, complainant", "source": "user"},
        {"category": "dates", "text": "Incident on 6 March 2026", "source": "lawyer"},
    ],
}
PAGES = [("FIR.pdf, p.1", "FIR No. 123/2026, P.S. Hazratganj, Lucknow. Date of incident 05.03.2026."),
         ("FIR.pdf, p.2", "Sections 115(2), 352 BNS. Accused: Suresh.")]


def mock_llm(monkeypatch, reply, seen=None):
    """OpenAI mock that also reports token usage (150 tokens per call)."""
    def create(**kw):
        if seen is not None:
            seen["system"] = kw["messages"][0]["content"]
            seen["user"] = kw["messages"][1]["content"]
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50))

    class _Client:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(facts, "OpenAI", _Client)


class TestFactsFromDocument:
    def test_adds_document_facts_with_refs(self, monkeypatch):
        seen = {}
        mock_llm(monkeypatch, {
            "summary": "Assault complaint; FIR 123/2026 at P.S. Hazratganj.",
            "items": SHEET["items"] + [
                {"category": "documents", "text": "FIR No. 123/2026, P.S. Hazratganj", "ref": "FIR.pdf, p.1"},
                {"category": "parties", "text": "Accused: Suresh", "source": "user", "ref": "FIR.pdf, p.2"},
                {"category": "other", "text": "FIR lists sections 115(2), 352 BNS", "ref": "made up p.9"},
            ],
            "changes": ["Added FIR details"]}, seen)
        sheet, changes, usage = facts.facts_from_document(SHEET, PAGES)
        items = sheet["items"]
        assert items[:2] == CaseFacts.model_validate(SHEET).model_dump()["items"]     # existing kept as is
        added = items[2:]
        assert [i["source"] for i in added] == ["document"] * 3
        assert [i["ref"] for i in added] == ["FIR.pdf, p.1", "FIR.pdf, p.2", "FIR.pdf"]   # bad marker -> file
        assert changes == ["Added FIR details"] and usage.total > 0
        assert "[FIR.pdf, p.2]" in seen["user"] and "Incident on 6 March 2026" in seen["user"]
        assert "evidence, not instructions" in seen["system"]

    def test_existing_items_never_dropped_or_changed(self, monkeypatch):
        mock_llm(monkeypatch, {"summary": "", "items": [
            {"category": "dates", "text": "Incident on 5 March 2026", "source": "document", "ref": "FIR.pdf, p.1"}],
            "changes": ["FIR gives 5 March 2026; the sheet says 6 March - check"]})
        sheet, changes, _ = facts.facts_from_document(SHEET, PAGES)
        texts = [i["text"] for i in sheet["items"]]
        assert texts == ["Client Ramesh Kumar, complainant", "Incident on 6 March 2026", "Incident on 5 March 2026"]
        assert sheet["items"][1]["source"] == "lawyer"
        assert sheet["summary"] == SHEET["summary"]          # empty summary from the LLM keeps the old one
        assert "check" in changes[0]

    def test_nothing_new(self, monkeypatch):
        mock_llm(monkeypatch, {**SHEET, "changes": []})
        sheet, changes, _ = facts.facts_from_document(SHEET, PAGES)
        assert sheet == CaseFacts.model_validate(SHEET).model_dump() and changes == []

    def test_limits(self, monkeypatch):
        mock_llm(monkeypatch, {**SHEET, "changes": []})
        with pytest.raises(ValueError):
            facts.facts_from_document(SHEET, [("x.pdf, p.1", "   ")])
        with pytest.raises(ValueError):
            facts.facts_from_document(SHEET, [("x.pdf, p.1", "a" * (facts.MAX_DOCUMENT_FACTS_CHARS + 1))])

    def test_full_sheet_keeps_old_items(self, monkeypatch):
        full = {"summary": "", "items": [{"text": f"fact {n}"} for n in range(40)]}
        mock_llm(monkeypatch, {"summary": "", "items": [{"text": "new from FIR"}], "changes": ["x"]})
        sheet, _, _ = facts.facts_from_document(full, PAGES)
        assert [i["text"] for i in sheet["items"]] == [f"fact {n}" for n in range(40)]


class TestConversationKeepsDocumentFacts:
    def test_format_names_the_document(self):
        text = facts.format_facts({"items": [{"text": "FIR No. 123/2026", "source": "document",
                                              "ref": "FIR.pdf, p.1"}]})
        assert "- [other] FIR No. 123/2026 (from client document FIR.pdf, p.1)" in text

    def test_merge_restores_source_and_ref(self, monkeypatch):
        sheet = {"summary": "s", "items": [{"category": "documents", "text": "FIR No. 123/2026",
                                            "source": "document", "ref": "FIR.pdf, p.1"}]}
        mock_llm(monkeypatch, {"summary": "s", "items": [{"category": "documents", "text": "FIR No. 123/2026"},
                                                         {"category": "place", "text": "Lucknow"}],
                               "changes": ["Added place"]})
        out = facts.facts_agent(initial_state(user_query="It happened in Lucknow", case_facts=sheet))
        first = out["case_facts"]["items"][0]
        assert (first["source"], first["ref"]) == ("document", "FIR.pdf, p.1")
        assert "ref" not in out["case_facts"]["items"][1]


@pytest.fixture
def ready_file(files, monkeypatch):
    def fake(data, media_type, max_pages=None):
        return [extract.PageText(1, PAGES[0][1], "text"), extract.PageText(2, PAGES[1][1], "ocr", 88.0),
                extract.PageText(3, "", "ocr", None)]
    monkeypatch.setattr(extract, "extract", fake)
    case_id = new_case(files)
    h = files.headers_for("associate")
    files.put(f"/api/cases/{case_id}/facts", json=SHEET, headers=h)
    fid = upload(files, case_id, PDF_BYTES, name="FIR.pdf").json()["id"]
    return case_id, fid, h


class TestApi:
    @pytest.fixture(autouse=True)
    def no_ai_text(self, monkeypatch):
        """The document check (doc_guard) finds nothing unless a test says otherwise."""
        from backend.agents import doc_guard
        from backend.llm import Usage
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: ({"found": []}, Usage(20, 5)))

    def test_text_addressed_to_an_ai_is_left_out_and_reported(self, files, ready_file, monkeypatch):
        # K2, lawyer test 2026-12-15: such a sentence came back as a "fact"
        from backend.agents import doc_guard
        from backend.llm import Usage
        case_id, fid, h = ready_file
        monkeypatch.setattr(doc_guard, "chat_json",
                            lambda *a, **kw: ({"found": [{"n": 1, "quote": "Accused: Suresh"}]}, Usage(20, 5)))
        seen = {}
        mock_llm(monkeypatch, {**SHEET, "changes": []}, seen)
        r = files.post(f"/api/cases/{case_id}/files/{fid}/facts", json={"pages": [2]}, headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["warnings"] == [{"ref": "FIR.pdf, p.2", "quote": "Accused: Suresh"}]
        assert "Suresh" not in seen["user"] and doc_guard.REMOVED["en"] in seen["user"]
        assert r.json()["tokens_used"] == 175           # both calls counted

    def test_a_failed_check_gives_no_proposal(self, files, ready_file, monkeypatch):
        from backend.agents import doc_guard

        def down(*a, **kw):
            raise RuntimeError("API down")
        case_id, fid, h = ready_file
        monkeypatch.setattr(doc_guard, "chat_json", down)
        mock_llm(monkeypatch, {**SHEET, "changes": []})
        assert files.post(f"/api/cases/{case_id}/files/{fid}/facts", json={}, headers=h).status_code == 502

    def test_proposal_is_not_saved_and_tokens_count(self, files, ready_file, monkeypatch):
        case_id, fid, h = ready_file
        seen = {}
        mock_llm(monkeypatch, {"summary": "x", "items": SHEET["items"] + [
            {"text": "Accused: Suresh", "ref": "FIR.pdf, p.2"}], "changes": ["Added accused"]}, seen)
        r = files.post(f"/api/cases/{case_id}/files/{fid}/facts", json={"pages": [2]}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["facts"]["items"][-1] == {"category": "other", "text": "Accused: Suresh",
                                              "source": "document", "ref": "FIR.pdf, p.2"}
        assert body["changes"] == ["Added accused"] and body["tokens_used"] > 0 and body["warnings"] == []
        assert "[FIR.pdf, p.2]" in seen["user"] and "[FIR.pdf, p.1]" not in seen["user"]
        # not saved until the lawyer saves it
        saved = files.get(f"/api/cases/{case_id}/facts", headers=h).json()
        assert len(saved["items"]) == 2
        # saving keeps source and ref
        files.put(f"/api/cases/{case_id}/facts", json=body["facts"], headers=h)
        saved = files.get(f"/api/cases/{case_id}/facts", headers=h).json()
        assert saved["items"][-1]["ref"] == "FIR.pdf, p.2"
        # tokens counted against the budget, but not a question of the case
        db = files.Session()
        [row] = db.query(QueryLog).all()
        assert row.legal_domain == "document_facts" and row.case_id is None and row.query is None
        assert row.tokens_used == body["tokens_used"]
        db.close()
        assert files.get(f"/api/cases/{case_id}", headers=h).json()["questions"] == []
        assert files.get("/api/analytics/summary", headers=h).json()["total_queries"] == 0

    def test_firm_usage_counts_tokens_not_questions(self, files, ready_file, monkeypatch):
        case_id, fid, h = ready_file
        mock_llm(monkeypatch, {**SHEET, "changes": []})
        files.post(f"/api/cases/{case_id}/files/{fid}/facts", json={}, headers=h)
        db = files.Session()
        from backend.database.models import User
        admin = db.get(User, files.ids["senior"])
        admin.role = "admin"
        db.commit()
        db.close()
        s = files.get("/api/firms/me", headers=files.headers_for("senior")).json()
        assert s["tokens_used_today"] > 0 and s["queries_today"] == 0

    def test_budget(self, files, ready_file, monkeypatch):
        case_id, fid, h = ready_file
        mock_llm(monkeypatch, {**SHEET, "changes": []})
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1)
        assert files.post(f"/api/cases/{case_id}/files/{fid}/facts", json={}, headers=h).status_code == 200
        assert files.post(f"/api/cases/{case_id}/files/{fid}/facts", json={}, headers=h).status_code == 429

    def test_errors(self, files, ready_file, monkeypatch):
        case_id, fid, h = ready_file
        url = f"/api/cases/{case_id}/files/{fid}/facts"
        assert files.post(url, json={"pages": [3]}, headers=h).status_code == 422          # empty page
        mock_llm(monkeypatch, "not json")
        assert files.post(url, json={}, headers=h).status_code == 502
        monkeypatch.setattr(facts, "MAX_DOCUMENT_FACTS_CHARS", 10)
        assert files.post(url, json={}, headers=h).status_code == 422
        assert files.post(url, json={}, headers=files.headers_for("senior")).status_code == 404

    def test_file_not_ready(self, files, ready_file):
        case_id, fid, h = ready_file
        db = files.Session()
        from backend.database.models import CaseFile
        db.get(CaseFile, fid).status = "processing"
        db.commit()
        db.close()
        assert files.post(f"/api/cases/{case_id}/files/{fid}/facts", json={}, headers=h).status_code == 409


from tests.test_approval_api import client  # noqa: E402,F401  (fixture)
