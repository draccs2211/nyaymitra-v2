"""
Case files, step 5: questions on a case use the relevant passages of its files.
Embeddings faked (hashed bag of words), LLMs mocked — no model download, no paid calls.
Run: pytest tests/test_case_file_search.py -v
"""
import hashlib
import json

import numpy as np
import pytest

from backend.agents import analysis, research
from backend.case_files import extract, search
from backend.database.models import CaseFileChunk
from backend.rag.hybrid_search import tokenize
from backend.state import initial_state
from tests.test_case_files_api import PDF_BYTES, files, new_case, upload  # noqa: F401  (fixtures)

RENT = ("This rent agreement is made at Lucknow on 1 April 2025 between landlord Suresh Gupta and "
        "tenant Ramesh Kumar. Monthly rent Rs 15,000 payable by the 5th. Security deposit Rs 50,000 "
        "refundable on vacating the premises.")
FIR = ("FIR No. 123/2026, Police Station Hazratganj. The complainant states that on 5 March 2026 "
       "the accused assaulted him near the market. Sections 115(2), 352 BNS.")
NOTICE = "किरायेदार ने तीन महीने का किराया नहीं दिया है। मकान मालिक ने नोटिस भेजा।"


def fake_vectors(texts):
    out = []
    for t in texts:
        v = np.zeros(128, dtype=np.float32)
        for tok in tokenize(t):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 128] += 1
        out.append(v.tolist())
    return out


@pytest.fixture
def fake_embed(monkeypatch):
    monkeypatch.setattr(search, "_embed", fake_vectors)


@pytest.fixture
def case_with_files(files, fake_embed, monkeypatch):
    """A case with a rent agreement (2 pages), an FIR and a Hindi notice photo."""
    texts = {b"RENT": [RENT, "Signed by both parties in the presence of two witnesses."],
             b"FIR": [FIR], b"NOTICE": [NOTICE]}

    def fake_extract(data, media_type, max_pages=None):
        key = next(k for k in texts if k in data)
        return [extract.PageText(i, t, "text") for i, t in enumerate(texts[key], start=1)]
    monkeypatch.setattr(extract, "extract", fake_extract)
    case_id = new_case(files)
    ids = {name: upload(files, case_id, PDF_BYTES + key, name=name).json()["id"]
           for name, key in (("rent agreement.pdf", b"RENT"), ("FIR.pdf", b"FIR"), ("notice.pdf", b"NOTICE"))}
    return case_id, ids


def find(files, case_id, queries, user="associate", k=3):
    db = files.Session()
    try:
        return search.search_case(db, case_id, files.ids[user], queries, k=k)
    finally:
        db.close()


class TestChunks:
    def test_spans_cover_text_with_overlap(self):
        text = " ".join(f"word{i}" for i in range(400))
        spans = search.chunk_spans(text, size=200, overlap=40)
        assert spans[0][0] == 0 and spans[-1][1] == len(text)
        for (a1, b1), (a2, b2) in zip(spans, spans[1:]):
            assert a2 < b1 and a2 > a1                      # overlapping, moving forward
            assert text[a2 - 1] == " "                      # starts at a word
        assert all(b - a <= 200 for a, b in spans)

    def test_empty_and_short(self):
        assert search.chunk_spans("   \n ") == []
        assert search.chunk_spans("FIR No. 1") == [(0, 9)]

    def test_no_space_text_still_progresses(self):
        spans = search.chunk_spans("x" * 1500, size=700, overlap=120)
        assert spans[-1][1] == 1500 and len(spans) < 10

    def test_embeddings_stored_encrypted(self, files, case_with_files):
        db = files.Session()
        chunks = db.query(CaseFileChunk).all()
        assert len(chunks) == 4 and all(c.embedding_enc for c in chunks)
        vec = search._vec_dec(chunks[0].embedding_enc)
        assert vec.shape == (128,)
        db.close()


class TestSearch:
    def test_relevant_passage_first_unrelated_left_out(self, files, case_with_files):
        case_id, _ = case_with_files
        hits = find(files, case_id, ["When must the security deposit be refunded?", "security deposit refund"])
        assert hits[0]["ref"] == "rent agreement.pdf, p.1"
        assert "Security deposit Rs 50,000" in hits[0]["text"]
        assert "FIR.pdf, p.1" not in [h["ref"] for h in hits]

    def test_numbers_match(self, files, case_with_files):
        case_id, _ = case_with_files
        hits = find(files, case_id, ["What does FIR 123/2026 say?"])
        assert hits[0]["ref"] == "FIR.pdf, p.1"

    def test_hindi_passage(self, files, case_with_files):
        case_id, _ = case_with_files
        hits = find(files, case_id, ["किरायेदार ने किराया नहीं दिया"])
        assert hits[0]["ref"] == "notice.pdf, p.1"

    def test_nothing_relevant(self, files, case_with_files):
        case_id, _ = case_with_files
        assert find(files, case_id, ["What is the punishment for cheque bounce?"]) == []

    def test_only_this_users_ready_files_of_this_case(self, files, case_with_files):
        case_id, ids = case_with_files
        assert find(files, case_id, ["security deposit"], user="senior") == []
        other_case = new_case(files, title="Other")
        assert find(files, other_case, ["security deposit"]) == []
        db = files.Session()
        from backend.database.models import CaseFile
        db.get(CaseFile, ids["rent agreement.pdf"]).status = "failed"
        db.commit()
        db.close()
        assert all(not h["ref"].startswith("rent") for h in find(files, case_id, ["security deposit refund"]))

    def test_corrected_page_is_searched(self, files, case_with_files):
        case_id, ids = case_with_files
        h = files.headers_for("associate")
        files.put(f"/api/cases/{case_id}/files/{ids['FIR.pdf']}/pages/1",
                  json={"text": "FIR No. 124/2026 registered at Police Station Gomti Nagar."}, headers=h)
        hits = find(files, case_id, ["Gomti Nagar police station"])
        assert hits[0]["ref"] == "FIR.pdf, p.1" and "Gomti Nagar" in hits[0]["text"]

    def test_without_embeddings_words_still_match(self, files, case_with_files, monkeypatch):
        case_id, _ = case_with_files
        monkeypatch.setattr(search, "_embed", lambda texts: None)
        hits = find(files, case_id, ["security deposit refundable"])
        assert hits[0]["ref"] == "rent agreement.pdf, p.1"

    def test_deleted_file_leaves_no_chunks(self, files, case_with_files):
        case_id, ids = case_with_files
        files.delete(f"/api/cases/{case_id}/files/{ids['FIR.pdf']}", headers=files.headers_for("associate"))
        db = files.Session()
        assert db.query(CaseFileChunk).filter(CaseFileChunk.file_id == ids["FIR.pdf"]).count() == 0
        db.close()


class TestResearch:
    def test_research_adds_case_passages(self, files, case_with_files, monkeypatch):
        case_id, _ = case_with_files
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: [])
        monkeypatch.setattr(research, "CASE_DB_FACTORY", files.Session)
        out = research.research_agent(initial_state(
            user_query="Landlord is not returning the deposit", search_query_en="security deposit refund",
            case_id=case_id, user_id=files.ids["associate"]))
        assert out["case_documents"][0]["ref"] == "rent agreement.pdf, p.1"

    def test_no_case_no_search(self, monkeypatch):
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: [])
        called = []
        monkeypatch.setattr(research, "CASE_DB_FACTORY", lambda: called.append(1))
        out = research.research_agent(initial_state(user_query="What is BNS 318?"))
        assert out["case_documents"] == [] and called == []

    def test_search_failure_does_not_break_research(self, monkeypatch):
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: [])

        def broken():
            raise RuntimeError("db down")
        monkeypatch.setattr(research, "CASE_DB_FACTORY", broken)
        out = research.research_agent(initial_state(user_query="deposit", case_id="c1", user_id="u1"))
        assert out["case_documents"] == []


CASE_DOCS = [{"ref": "FIR.pdf, p.1", "text": "FIR No. 123/2026 ... Sections 115(2), 352 BNS. Rent unpaid for 3 months."}]


class TestAnalysis:
    def test_passages_outside_legal_context(self):
        prompt = analysis._build_prompt(initial_state(user_query="What next?", case_documents=CASE_DOCS))
        docs_at, law_at = prompt.index("CLIENT DOCUMENTS"), prompt.index("LEGAL CONTEXT:")
        assert docs_at < law_at and "[FIR.pdf, p.1] FIR No. 123/2026" in prompt[docs_at:law_at]
        assert "CLIENT DOCUMENTS are passages" in analysis.SYSTEM_PROMPT
        assert "CLIENT DOCUMENTS" not in analysis._build_prompt(initial_state(user_query="What next?"))

    def test_document_sections_are_not_verified_law_but_durations_are_facts(self, monkeypatch):
        from tests.test_agent_outputs import fake_openai
        reply = {"summary": "The FIR lists section 115(2) BNS; rent unpaid for 3 months (FIR.pdf, p.1).",
                 "applicable_law": [], "action_plan": [], "evidence_needed": [], "missing_facts": [],
                 "uncertainties": [], "questions_for_lawyer": [], "timeline": "", "costs": ""}
        monkeypatch.setattr(analysis, "OpenAI", fake_openai(json.dumps(reply)))
        out = analysis.analysis_agent(initial_state(user_query="What next?", case_documents=CASE_DOCS))
        flagged = out["analysis_unverified_citations"]
        assert "115" in flagged or "115(2)" in flagged          # only in the document: not verified law
        assert not any("3 months" in f for f in flagged)        # a duration from the client's document


class TestQueryApi:
    def test_case_with_files_passes_case_and_skips_cache(self, files, case_with_files, mocked_agents, monkeypatch):
        case_id, _ = case_with_files
        mocked_agents(["research"])
        monkeypatch.setattr(research, "CASE_DB_FACTORY", files.Session)
        from backend import main
        calls = []
        monkeypatch.setattr(main, "get_cached_query", lambda *a, **kw: calls.append("get"))
        monkeypatch.setattr(main, "set_cached_query", lambda *a, **kw: calls.append("set"))
        r = files.post("/api/query", json={"query": "Is the security deposit refundable?", "case_id": case_id},
                       headers=files.headers_for("associate"))
        assert r.status_code == 200, r.text
        refs = r.json()["case_documents"]
        assert refs[0] == "rent agreement.pdf, p.1" and "FIR.pdf, p.1" not in refs
        assert calls == []

    def test_without_case_cache_is_used(self, files, mocked_agents, monkeypatch):
        mocked_agents(["research"])
        from backend import main
        calls = []
        monkeypatch.setattr(main, "get_cached_query", lambda *a, **kw: calls.append("get"))
        monkeypatch.setattr(main, "set_cached_query", lambda *a, **kw: calls.append("set"))
        r = files.post("/api/query", json={"query": "What is section 406?"}, headers=files.headers_for("associate"))
        assert r.status_code == 200 and r.json()["case_documents"] == []
        assert calls == ["get", "set"]


from tests.test_approval import mocked_agents  # noqa: E402,F401  (fixture)
from tests.test_approval_api import client  # noqa: E402,F401  (fixture)
