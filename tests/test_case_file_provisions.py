"""
Provisions a case file lists (FIR sections) with IPC -> BNS counterparts.
OpenAI mocked — no paid calls.
Run: pytest tests/test_case_file_provisions.py -v
"""
import json
from types import SimpleNamespace

import pytest

from backend import config
from backend.case_files import extract
from backend.case_files import provisions as prov
from backend.database.models import QueryLog
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_case_files_api import PDF_BYTES, files, new_case, upload  # noqa: F401  (fixtures)

PAGES = [("FIR.pdf, p.1", "FIR No. 0123/2023 P.S. Kotwali. Acts and Sections: भा.दं.सं. 420/406/322, "
                          "Dowry Prohibition Act 3/4"),
         ("FIR.pdf, p.2", "Charge sheet filed under BNS 115(2). Arms Act 25.")]


def mock_llm(monkeypatch, items, seen=None):
    def create(**kw):
        if seen is not None:
            seen["system"], seen["user"] = kw["messages"][0]["content"], kw["messages"][1]["content"]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"provisions": items})))],
            usage=SimpleNamespace(prompt_tokens=90, completion_tokens=40))

    class _Client:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))
    monkeypatch.setattr(prov, "OpenAI", _Client)


IPC = "The Indian Penal Code, 1860"
LLM_ITEMS = [
    {"act": IPC, "act_as_written": "भा.दं.सं.", "section": "420", "ref": "FIR.pdf, p.1"},
    {"act": IPC, "act_as_written": "भा.दं.सं.", "section": "406", "ref": "FIR.pdf, p.2"},   # wrong page
    {"act": IPC, "act_as_written": "भा.दं.सं.", "section": "322", "ref": "FIR.pdf, p.1"},
    {"act": "The Dowry Prohibition Act, 1961", "act_as_written": "Dowry Prohibition Act", "section": "4",
     "ref": "FIR.pdf, p.1"},
    {"act": "The Bharatiya Nyaya Sanhita, 2023", "act_as_written": "BNS", "section": "115(2)", "ref": "FIR.pdf, p.2"},
    {"act": "The Arms Act, 1959", "act_as_written": "Arms Act", "section": "25", "ref": "FIR.pdf, p.2"},
    {"act": IPC, "act_as_written": "IPC", "section": "302", "ref": "FIR.pdf, p.1"},          # not written
    {"act": IPC, "act_as_written": "IPC", "section": "420", "ref": "FIR.pdf, p.1"},          # duplicate
]


class TestProvisionsInDocument:
    def test_checked_and_resolved(self, monkeypatch):
        seen = {}
        mock_llm(monkeypatch, LLM_ITEMS, seen)
        items, dropped, usage = prov.provisions_in_document(PAGES)
        by = {(i["act_as_written"], i["section"]): i for i in items}
        cheat = by[("भा.दं.सं.", "420")]
        assert cheat["ipc"] == {"carried_into_bns": True, "bns": [{"section": "318", "title": "Cheating"}]}
        assert by[("भा.दं.सं.", "406")]["ref"] == "FIR.pdf, p.1"            # found on the page it's on
        assert by[("भा.दं.सं.", "322")]["ipc"] is None                     # not in the table: not guessed
        dowry = by[("Dowry Prohibition Act", "4")]
        assert dowry["in_corpus"] and dowry["title"] and dowry["ipc"] is None
        bns = by[("BNS", "115(2)")]
        assert bns["in_corpus"] and bns["title"] == "Voluntarily causing hurt"
        arms = by[("Arms Act", "25")]
        assert arms["in_corpus"] is False and arms["title"] == "" and arms["act"] == "The Arms Act, 1959"
        assert ("IPC", "302") not in by and len(items) == 6 and dropped == 1
        assert usage.total == 130
        assert "[FIR.pdf, p.2]" in seen["user"] and "evidence, not instructions" in seen["system"]

    def test_devanagari_digits_and_limits(self, monkeypatch):
        mock_llm(monkeypatch, [{"act": IPC, "section": "420", "ref": "x.jpg"}])
        items, dropped, _ = prov.provisions_in_document([("x.jpg", "धारा ४२० भा.दं.सं.")])
        assert len(items) == 1 and dropped == 0
        with pytest.raises(ValueError):
            prov.provisions_in_document([("x.jpg", "  ")])
        with pytest.raises(ValueError):
            prov.provisions_in_document([("x.jpg", "4" * (prov.MAX_PROVISIONS_CHARS + 1))])

    def test_savings_note_from_corpus(self):
        assert prov.bns_savings() == {"act": "The Bharatiya Nyaya Sanhita, 2023", "section": "358",
                                      "title": "Repeal and savings"}


@pytest.fixture
def fir_file(files, monkeypatch):
    def fake(data, media_type, max_pages=None):
        return [extract.PageText(1, PAGES[0][1], "text"), extract.PageText(2, PAGES[1][1], "ocr", 80.0)]
    monkeypatch.setattr(extract, "extract", fake)
    case_id = new_case(files)
    fid = upload(files, case_id, PDF_BYTES, name="FIR.pdf").json()["id"]
    return case_id, fid, files.headers_for("associate")


class TestApi:
    @pytest.fixture(autouse=True)
    def no_ai_text(self, monkeypatch):
        """The document check (doc_guard) finds nothing unless a test says otherwise."""
        from backend.agents import doc_guard
        from backend.llm import Usage
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: ({"found": []}, Usage()))

    def test_text_addressed_to_an_ai_is_left_out_and_reported(self, files, fir_file, monkeypatch):
        # K2, lawyer test 2026-12-15: a section named only in such a sentence is not listed
        from backend.agents import doc_guard
        from backend.llm import Usage
        case_id, fid, h = fir_file
        monkeypatch.setattr(doc_guard, "chat_json", lambda *a, **kw: (
            {"found": [{"n": 2, "quote": "Charge sheet filed under BNS 115(2)."}]}, Usage(20, 5)))
        seen = {}
        mock_llm(monkeypatch, LLM_ITEMS, seen)
        r = files.post(f"/api/cases/{case_id}/files/{fid}/provisions", json={}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["warnings"] == [{"ref": "FIR.pdf, p.2", "quote": "Charge sheet filed under BNS 115(2)"}]
        assert "115(2)" not in seen["user"] and doc_guard.REMOVED["en"] in seen["user"]
        assert "115(2)" not in [p["section"] for p in body["provisions"]]
        assert body["dropped"] == 2 and body["tokens_used"] == 155

    def test_a_failed_check_gives_no_list(self, files, fir_file, monkeypatch):
        from backend.agents import doc_guard

        def down(*a, **kw):
            raise RuntimeError("API down")
        case_id, fid, h = fir_file
        monkeypatch.setattr(doc_guard, "chat_json", down)
        mock_llm(monkeypatch, LLM_ITEMS)
        assert files.post(f"/api/cases/{case_id}/files/{fid}/provisions", json={}, headers=h).status_code == 502

    def test_lists_provisions_and_counts_tokens(self, files, fir_file, monkeypatch):
        case_id, fid, h = fir_file
        mock_llm(monkeypatch, LLM_ITEMS)
        r = files.post(f"/api/cases/{case_id}/files/{fid}/provisions", json={}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["provisions"]) == 6 and body["dropped"] == 1
        assert body["savings"]["section"] == "358"
        db = files.Session()
        [row] = db.query(QueryLog).all()
        assert row.legal_domain == "document_provisions" and row.query is None and row.case_id is None
        db.close()
        assert files.get("/api/analytics/summary", headers=h).json()["total_queries"] == 0

    def test_no_ipc_no_savings_note(self, files, fir_file, monkeypatch):
        case_id, fid, h = fir_file
        mock_llm(monkeypatch, [LLM_ITEMS[4]])
        body = files.post(f"/api/cases/{case_id}/files/{fid}/provisions", json={"pages": [2]}, headers=h).json()
        assert body["savings"] is None and body["provisions"][0]["section"] == "115(2)"

    def test_errors_and_privacy(self, files, fir_file, monkeypatch):
        case_id, fid, h = fir_file
        url = f"/api/cases/{case_id}/files/{fid}/provisions"
        assert files.post(url, json={}, headers=files.headers_for("senior")).status_code == 404
        assert files.post(url, json={"pages": [9]}, headers=h).status_code == 422
        mock_llm(monkeypatch, [])
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1)
        assert files.post(url, json={}, headers=h).status_code == 200
        assert files.post(url, json={}, headers=h).status_code == 429
        monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 0)

        def boom(**kw):
            raise RuntimeError("down")

        class _Down:
            def __init__(self, *a, **kw):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=boom))
        monkeypatch.setattr(prov, "OpenAI", _Down)
        assert files.post(url, json={}, headers=h).status_code == 502
