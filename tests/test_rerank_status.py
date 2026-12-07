"""
Rerank status: when Cohere fails (e.g. 429 once a trial key's monthly or per-minute limit is used up), answers
fall back to RRF order; the state is shown to firm admins and in /ready so the quality drop is not silent.
Fake Cohere client, no network. Run: pytest tests/test_rerank_status.py -v
"""
import pytest

from backend.rag import hybrid_search
from backend.rag.hybrid_search import hybrid_rag
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_auth_b2b import admin, bearer  # noqa: F401  (fixture + helpers)

DOCS = [{"id": f"d{i}", "content": f"text {i}", "metadata": {}} for i in range(3)]


class LimitReached(Exception):
    status_code = 429


class FakeCohere:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0

    def rerank(self, query, documents, top_n, model):
        self.calls += 1
        if self.fail:
            raise LimitReached("trial key limit")

        class R:
            def __init__(self, i):
                self.index, self.relevance_score = i, 1.0 - i / 10
        return type("Resp", (), {"results": [R(i) for i in reversed(range(len(documents)))][:top_n]})()


@pytest.fixture
def cohere(monkeypatch):
    def install(fail=False):
        fake = FakeCohere(fail)
        monkeypatch.setattr(hybrid_rag, "cohere_client", fake)
        monkeypatch.setattr(hybrid_rag, "_rerank_disabled_until", 0.0)
        monkeypatch.setattr(hybrid_rag, "_rerank_last_error", None)
        monkeypatch.setattr(hybrid_rag, "rerank_fallbacks", 0)
        return fake
    return install


class TestRerankStatus:
    def test_off_without_a_key(self, monkeypatch):
        monkeypatch.setattr(hybrid_rag, "cohere_client", None)
        assert hybrid_rag.rerank_status()["state"] == "off"

    def test_ok_after_a_successful_call(self, cohere):
        cohere()
        out = hybrid_rag.rerank("q", DOCS, top_k=3)
        assert "rerank_score" in out[0]
        s = hybrid_rag.rerank_status()
        assert s["state"] == "ok" and s["last_error_status"] is None and s["fallbacks_since_start"] == 0

    def test_paused_after_a_limit_error_and_counts_fallbacks(self, cohere):
        fake = cohere(fail=True)
        assert hybrid_rag.rerank("q", DOCS, top_k=2) == DOCS[:2]           # RRF order, answer still served
        hybrid_rag.rerank("q", DOCS, top_k=2)                               # paused: Cohere not called again
        assert fake.calls == 1
        s = hybrid_rag.rerank_status()
        assert s["state"] == "paused" and s["last_error_status"] == 429
        assert 0 < s["paused_for_seconds"] <= hybrid_search.RERANK_DISABLE_SECONDS
        assert s["fallbacks_since_start"] == 2 and s["last_error_at"].endswith("+00:00")


class TestShown:
    def test_ready_marks_a_paused_reranker_degraded(self, client, cohere):
        cohere(fail=True)
        hybrid_rag.rerank("q", DOCS)
        check = client.get("/ready").json()["checks"]["cohere_rerank"]
        assert check["ok"] is False and check["state"] == "paused" and check["last_error_status"] == 429

    def test_firm_admin_sees_the_reranker_state(self, client, admin, cohere):
        cohere(fail=True)
        hybrid_rag.rerank("q", DOCS)
        r = client.get("/api/firms/me", headers=bearer(admin)).json()["reranker"]
        assert r["state"] == "paused" and r["last_error_status"] == 429 and r["paused_for_seconds"] > 0
        assert "fallbacks_since_start" not in r and "model" not in r

    def test_firm_admin_sees_ok(self, client, admin, cohere):
        cohere()
        assert client.get("/api/firms/me", headers=bearer(admin)).json()["reranker"]["state"] == "ok"
