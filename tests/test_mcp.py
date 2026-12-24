"""
MCP wiring tests (CLAUDE.md issue #8): client timeout/retry/fallback, real
in-process servers, and research-agent integration. No network, no paid APIs.
Run: pytest tests/test_mcp.py -v
"""
import asyncio

import pytest
from fastmcp import FastMCP

from backend import mcp_client
from backend.mcp_client import MCPCallError, call_tool, run_sync
from tests.test_pipeline import make_state


# ─── Client: timeout / retry / fallback ──────────────────────────────────────

@pytest.fixture
def flaky_server(monkeypatch):
    srv = FastMCP("flaky")
    calls = {"slow": 0, "boom": 0, "ok": 0}

    @srv.tool()
    async def ok(x: str) -> dict:
        calls["ok"] += 1
        return {"status": "success", "x": x}

    @srv.tool()
    async def slow_then_ok() -> dict:
        calls["slow"] += 1
        if calls["slow"] == 1:
            await asyncio.sleep(2)          # first attempt times out
        return {"status": "success", "attempt": calls["slow"]}

    @srv.tool()
    async def always_slow() -> dict:
        await asyncio.sleep(2)
        return {}

    @srv.tool()
    async def boom() -> dict:
        calls["boom"] += 1
        raise RuntimeError("tool bug")

    real = mcp_client._transport
    monkeypatch.setattr(mcp_client, "_transport", lambda s: srv if s == "flaky" else real(s))
    return calls


class TestMcpClient:
    @pytest.mark.asyncio
    async def test_success(self, flaky_server):
        assert await call_tool("flaky", "ok", {"x": "1"}) == {"status": "success", "x": "1"}

    @pytest.mark.asyncio
    async def test_timeout_then_retry_succeeds(self, flaky_server):
        out = await call_tool("flaky", "slow_then_ok", timeout=0.5, retries=1, backoff=0)
        assert out["attempt"] == 2

    @pytest.mark.asyncio
    async def test_retries_exhausted_raises(self, flaky_server):
        with pytest.raises(MCPCallError, match="2 attempt"):
            await call_tool("flaky", "always_slow", timeout=0.3, retries=1, backoff=0)

    @pytest.mark.asyncio
    async def test_tool_error_not_retried(self, flaky_server):
        with pytest.raises(MCPCallError, match="tool bug"):
            await call_tool("flaky", "boom", retries=3, backoff=0)
        assert flaky_server["boom"] == 1

    @pytest.mark.asyncio
    async def test_unknown_server(self):
        with pytest.raises(MCPCallError, match="Unknown MCP server"):
            await call_tool("nope", "x")

    def test_run_sync_without_loop(self, flaky_server):
        assert run_sync(call_tool("flaky", "ok", {"x": "a"}))["x"] == "a"

    @pytest.mark.asyncio
    async def test_run_sync_inside_running_loop(self, flaky_server):
        # agents are sync but may be called from async code; must not deadlock
        assert run_sync(call_tool("flaky", "ok", {"x": "b"}))["x"] == "b"

    def test_remote_url_override(self, monkeypatch):
        monkeypatch.setenv("MCP_LEGAL_REFERENCE_URL", "http://example.invalid/mcp")
        assert mcp_client._transport("legal_reference") == "http://example.invalid/mcp"


# ─── Real servers in-process (Redis down must not break them) ─────────────────

class TestServersInProcess:
    @pytest.mark.asyncio
    async def test_ipc_lookup(self):
        out = await call_tool("legal_reference", "get_ipc_section", {"section_number": " 498a "})
        assert out["status"] == "found"
        assert "85 BNS" in out["bns_equivalent"]

    @pytest.mark.asyncio
    async def test_ipc_unknown_section(self):
        out = await call_tool("legal_reference", "get_ipc_section", {"section_number": "999"})
        assert out["status"] == "not_found"

    @pytest.mark.asyncio
    async def test_kanoon_not_configured(self):
        out = await call_tool("indiankanoon", "search_case_laws", {"query": "deposit"})
        assert out["status"] == "error" and out["code"] == "not_configured"
        assert out["results"] == []


# ─── Research integration ────────────────────────────────────────────────────

RAG = [
    {"id": "ipc_section:a", "content": "Section 406 IPC / Section 316 BNS - Criminal breach of trust",
     "metadata": {"domain": "criminal", "doc_type": "ipc_section",
                  "act": "The Indian Penal Code, 1860", "section": "406"}},
    {"id": "legal_guidance:b", "content": "Security deposit return guidance",
     "metadata": {"domain": "property", "doc_type": "legal_guidance", "act": "", "section": ""}},
]


@pytest.fixture
def research(monkeypatch):
    from backend.agents import research as mod
    monkeypatch.setattr(mod.hybrid_rag, "search", lambda q, d=None, **kw: RAG)
    return mod


class TestSectionExtraction:
    @pytest.mark.parametrize("query,expected", [
        ("Is Section 420 IPC applicable?", ["420", "406"]),
        ("s. 498a of the IPC and 406 IPC", ["498A", "406"]),
        ("IPC 302 vs BNS 103", ["302", "406"]),
        ("धारा 376 IPC", ["376", "406"]),
        ("Section 154 CrPC and Rs 50000 deposit", ["406"]),    # non-IPC / amounts ignored
    ])
    def test_sections(self, research, query, expected):
        assert research.ipc_sections_to_lookup(query, RAG) == expected

    def test_capped(self, research):
        q = " ".join(f"Section {n} IPC" for n in range(300, 310))
        assert len(research.ipc_sections_to_lookup(q, [])) == research.MAX_SECTION_LOOKUPS


class TestResearchAgent:
    def test_real_mcp_servers(self, research):
        out = research.research_agent(make_state(user_query="landlord kept deposit, Section 420 IPC?",
                                                      search_terms_en="refund of security deposit"))
        assert out["source_status"] == {"indian_kanoon": "not_configured", "legal_reference": "ok"}
        assert out["kanoon_cases"] == []
        ids = [s["id"] for s in out["ipc_sections"]]
        assert ids == ["ipc_section:a", "mcp:legal_reference:ipc:420", "mcp:legal_reference:ipc:406"]
        mapped = out["ipc_sections"][1]
        assert "318 BNS" in mapped["content"] and mapped["source"] == "mcp"

    def test_kanoon_success_mapped(self, research, monkeypatch):
        real = research.call_tool

        async def fake(server, tool, args=None, **kw):
            if server == "indiankanoon":
                return {"status": "success", "results": [{
                    "title": "A v B", "citation": "", "court": "Allahabad High Court",
                    "date": "2021-03-01", "snippet": "deposit", "tid": 123,
                    "url": "https://indiankanoon.org/doc/123", "author": "X J"}]}
            return await real(server, tool, args, **kw)
        monkeypatch.setattr(research, "call_tool", fake)
        out = research.research_agent(make_state(user_query="deposit", search_terms_en="security deposit"))
        assert out["source_status"]["indian_kanoon"] == "ok"
        case = out["kanoon_cases"][0]
        assert case["tid"] == "123" and "author" not in case
        assert "verify" in case["source"].lower()

    def test_all_mcp_down_falls_back_to_rag(self, research, monkeypatch):
        async def down(*a, **kw):
            raise MCPCallError("connection refused")
        monkeypatch.setattr(research, "call_tool", down)
        out = research.research_agent(make_state(user_query="Section 420 IPC", search_terms_en="cheating"))
        assert out["source_status"] == {"indian_kanoon": "unavailable", "legal_reference": "unavailable"}
        assert [r["id"] for r in out["research_results"]] == ["ipc_section:a", "legal_guidance:b"]
        assert [s["id"] for s in out["ipc_sections"]] == ["ipc_section:a"]   # corpus only

    def test_case_law_search_runs_while_the_library_is_searched(self, research, monkeypatch):
        """Started first (it needs only the orchestrator's terms): the library search here waits until
        Indian Kanoon was called, which would time out if Kanoon still came after it."""
        import threading
        called = threading.Event()

        async def fake(server, tool, args=None, **kw):
            if server == "indiankanoon":
                called.set()
                return {"status": "success", "results": [{"title": "A v B", "url": "u", "tid": 7}]}
            return {"status": "not_found"}

        def search(q, d=None, **kw):
            assert called.wait(10), "case-law search did not start before the library search"
            return RAG
        monkeypatch.setattr(research, "call_tool", fake)
        monkeypatch.setattr(research.hybrid_rag, "search", search)
        out = research.research_agent(make_state(user_query="deposit", search_terms_en="security deposit"))
        assert out["source_status"]["indian_kanoon"] == "ok" and [c["tid"] for c in out["kanoon_cases"]] == ["7"]

    def test_case_law_error_still_raised(self, research, monkeypatch):
        async def broken(query, doctypes=None):
            raise RuntimeError("bug")
        monkeypatch.setattr(research, "_search_case_law", broken)
        with pytest.raises(RuntimeError):
            research.research_agent(make_state(user_query="deposit", search_terms_en="security deposit"))

    def test_no_sections_means_legal_reference_skipped(self, research, monkeypatch):
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: RAG[1:])
        out = research.research_agent(make_state(user_query="deposit"))
        assert out["source_status"]["legal_reference"] == "skipped"


class TestCaseLawCourts:
    """Supreme Court + the chosen state's High Court + tribunals (owner's choice 2026-12-24)."""

    def _courts(self, research, monkeypatch, jurisdiction):
        sent = []

        async def fake(server, tool, args=None, **kw):
            if server == "indiankanoon":
                sent.append(args["court"])
                return {"status": "success", "results": []}
            return {"status": "not_found"}
        monkeypatch.setattr(research, "call_tool", fake)
        research.research_agent(make_state(user_query="deposit", search_terms_en="security deposit",
                                           jurisdiction=jurisdiction))
        return sent

    def test_state_high_court(self, research, monkeypatch):
        assert self._courts(research, monkeypatch, "IN-UP") == ["supremecourt,allahabad,lucknow,consumer,cat,greentribunal"]
        assert self._courts(research, monkeypatch, "IN-TN") == ["supremecourt,chennai,consumer,cat,greentribunal"]

    def test_central_law_all_high_courts(self, research, monkeypatch):
        assert self._courts(research, monkeypatch, "IN") == ["supremecourt,highcourts,consumer,cat,greentribunal"]

    def test_every_state_offered_has_its_high_court(self, research):
        import re
        offered = re.findall(r'code: "(IN-[A-Z]{2})"', open("frontend/src/lib/jurisdictions.ts", encoding="utf-8").read())
        assert offered and set(offered) == set(research.HIGH_COURT_DOCTYPES)
        # only values the Indian Kanoon API documentation lists (read 2026-12-24)
        documented = {"allahabad", "lucknow", "delhi", "bombay", "karnataka", "chennai", "kolkata", "kolkata_app",
                      "gujarat", "rajasthan", "jodhpur", "madhyapradesh", "patna", "punjab", "kerala"}
        used = {v for courts in research.HIGH_COURT_DOCTYPES.values() for v in courts.split(",")}
        assert used <= documented
        assert set(research.TRIBUNAL_DOCTYPES.split(",")) <= {"consumer", "cat", "greentribunal"}   # no tax tribunals


class TestCaseLawQueryMinimisation:
    """Indian Kanoon gets the statutory terms / English rewrite, never the client's own words."""

    def _capture(self, research, monkeypatch):
        sent = []

        async def fake(server, tool, args=None, **kw):
            if server == "indiankanoon":
                sent.append(args["query"])
                return {"status": "success", "results": []}
            return {"status": "not_found"}
        monkeypatch.setattr(research, "call_tool", fake)
        return sent

    def test_statutory_terms_sent_not_user_text(self, research, monkeypatch):
        sent = self._capture(research, monkeypatch)
        research.research_agent(make_state(
            user_query="Ramesh Kumar of 12 Civil Lines was fired by ABC Industries without notice",
            search_query_en="worker dismissed without notice",
            search_terms_en="retrenchment, notice of retrenchment, retrenchment compensation"))
        # plain words (live check 2026-12-09: ORR phrases were slower and no better)
        assert sent == ["retrenchment notice of retrenchment retrenchment compensation"]

    def test_query_syntax_from_llm_is_neutralised(self, research, monkeypatch):
        sent = self._capture(research, monkeypatch)
        research.research_agent(make_state(user_query="x",
                                           search_terms_en='wages "due" ORR NOTT, doctypes: supremecourt'))
        assert sent == ["wages due doctypes supremecourt"]

    def test_judgments_only_no_retry_and_duplicates_dropped(self, research, monkeypatch):
        seen = {}

        async def fake(server, tool, args=None, **kw):
            if server == "indiankanoon":
                seen.update(args=args, kw=kw)
                return {"status": "success", "results": [
                    {"title": "A v B on 1 May, 2020", "url": "u1", "tid": 1},
                    {"title": "A  v  B on 1 May, 2020", "url": "u2", "tid": 2},
                    {"title": "C v D", "url": "u3", "tid": 3}]}
            return {"status": "not_found"}
        monkeypatch.setattr(research, "call_tool", fake)
        out = research.research_agent(make_state(user_query="x", search_terms_en="security deposit"))
        assert seen["args"]["court"] == research.KANOON_DOCTYPES   # courts only: no Act sections / Constitution articles
        assert seen["kw"]["retries"] == 0                         # every search is billed
        assert [c["tid"] for c in out["kanoon_cases"]] == ["1", "3"]

    def test_falls_back_to_english_rewrite(self, research, monkeypatch):
        sent = self._capture(research, monkeypatch)
        research.research_agent(make_state(user_query="Ramesh ka deposit nahi lauta",
                                           search_query_en="landlord not returning security deposit"))
        assert sent == ["landlord not returning security deposit"]

    def test_nothing_to_send_means_skipped(self, research, monkeypatch):
        sent = self._capture(research, monkeypatch)
        out = research.research_agent(make_state(user_query="Ramesh ka deposit nahi lauta"))
        assert sent == [] and out["source_status"]["indian_kanoon"] == "skipped"

    def test_skipped_explained_in_sources(self):
        from backend.agents.verification import verification_agent
        out = verification_agent(make_state(final_response="x" * 300,
                                            source_status={"indian_kanoon": "skipped"}))
        assert any("not run" in s and "no case law was searched" in s for s in out["verified_sources"])


class TestVerificationNotesMissingCaseLaw:
    def test_not_configured_noted(self):
        from backend.agents.verification import verification_agent
        out = verification_agent(make_state(final_response="x" * 300,
                                            source_status={"indian_kanoon": "not_configured"}))
        assert any("no case law was searched" in s for s in out["verified_sources"])

    def test_auth_failed_noted(self, research, monkeypatch):
        async def fake(server, tool, args=None, **kw):
            if server == "indiankanoon":
                return {"status": "error", "code": "auth_failed", "results": []}
            return {"status": "not_found"}
        monkeypatch.setattr(research, "call_tool", fake)
        out = research.research_agent(make_state(user_query="x", search_terms_en="security deposit"))
        assert out["source_status"]["indian_kanoon"] == "auth_failed"
        from backend.agents.verification import verification_agent
        v = verification_agent(make_state(final_response="x" * 300, source_status=out["source_status"]))
        assert any("refused the request" in s for s in v["verified_sources"])

    def test_ok_not_noted(self):
        from backend.agents.verification import verification_agent
        out = verification_agent(make_state(final_response="x" * 300,
                                            source_status={"indian_kanoon": "ok"}))
        assert not any("no case law" in s for s in out["verified_sources"])


# ─── Indian Kanoon HTTP contract (fake transport, no network, no cost) ───────

class TestIndianKanoonRequests:
    @pytest.fixture
    def kanoon(self, monkeypatch):
        from backend.mcp_servers import indiankanoon_mcp as ik
        sent = []

        class FakeResponse:
            status_code = 200

            def json(self):
                return {"found": "1", "docs": [{"tid": 123, "title": "A v B", "headline": "deposit",
                                                "docsource": "Allahabad High Court"}]}

        class FakeClient:
            def __init__(self, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, params=None, headers=None):
                sent.append({"method": "POST", "url": url, "params": params or {}, "headers": headers})
                return FakeResponse()

            async def get(self, *a, **kw):
                raise AssertionError("Indian Kanoon API must be called with POST")

        monkeypatch.setattr(ik, "INDIAN_KANOON_API_KEY", "test-token")
        monkeypatch.setattr(ik.httpx, "AsyncClient", FakeClient)
        return ik, sent

    @pytest.mark.asyncio
    async def test_search_uses_post_token_and_doctypes(self, kanoon):
        ik, sent = kanoon
        out = await ik.search_case_laws("security deposit", court="allahabad", year_from=2015, year_to=2020)
        req, = sent
        assert req["method"] == "POST" and req["url"].endswith("/search/")
        assert req["headers"]["Authorization"] == "Token test-token"
        q = req["params"]["formInput"]
        assert "doctypes:allahabad" in q and "docsource:" not in q
        assert "fromdate:01-01-2015" in q and "todate:31-12-2020" in q
        assert out["status"] == "success" and out["results"][0]["url"] == "https://indiankanoon.org/doc/123"

    @pytest.mark.asyncio
    async def test_html_stripped_and_found_read(self, kanoon, monkeypatch):
        ik, sent = kanoon

        class Html:
            status_code = 200

            def json(self):
                return {"found": "1 - 10 of 2345", "docs": [{
                    "tid": 7, "title": "A <b>v</b> B &amp; Ors",
                    "headline": "refund of <b>security</b> <b>deposit</b>s<br/>within time"}]}

        async def post(self, url, params=None, headers=None):
            return Html()
        monkeypatch.setattr(ik.httpx.AsyncClient, "post", post)
        out = await ik.search_case_laws("security deposit")
        assert out["total_found"] == "1 - 10 of 2345"
        r = out["results"][0]
        assert r["title"] == "A v B & Ors"
        assert r["snippet"] == "refund of security deposits within time"

    @pytest.mark.asyncio
    async def test_403_reported_as_auth_failed(self, kanoon, monkeypatch):
        ik, _ = kanoon

        class Denied:
            status_code = 403

        async def post(self, url, params=None, headers=None):
            return Denied()
        monkeypatch.setattr(ik.httpx.AsyncClient, "post", post)
        out = await ik.search_case_laws("security deposit")
        assert out["status"] == "error" and out["code"] == "auth_failed"

    @pytest.mark.asyncio
    async def test_doc_details_uses_post(self, kanoon):
        ik, sent = kanoon
        await ik.get_case_details("123")
        assert sent[0]["method"] == "POST" and sent[0]["url"].endswith("/doc/123/")


def test_kanoon_server_claims_no_validity_check():
    """Indian Kanoon is discovery only: no tool may claim to tell whether a case is still good law."""
    import inspect
    from backend.mcp_servers import indiankanoon_mcp as ik
    assert not hasattr(ik, "check_case_validity")
    source = inspect.getsource(ik).lower()
    for line in source.splitlines():
        if "overruled" in line:
            assert "cannot" in line or "removed" in line or line.strip().startswith("#"), line


class TestCaseLawStatus:
    """Last Indian Kanoon outcome for /ready and the firm admin page (a refused token or an empty
    prepaid balance otherwise only shows under each answer)."""

    def _run(self, research, monkeypatch, reply):
        async def fake(server, tool, args=None, **kw):
            if server == "indiankanoon":
                return reply
            return {"status": "not_found"}
        monkeypatch.setattr(research, "call_tool", fake)
        research.research_agent(make_state(user_query="x", search_terms_en="security deposit"))

    def test_off_without_key(self, research):
        assert research.case_law_status() == {"state": "off"}

    def test_refused_then_ok(self, research, monkeypatch):
        from backend.mcp_servers import indiankanoon_mcp as ik
        monkeypatch.setattr(ik, "INDIAN_KANOON_API_KEY", "test-token")
        monkeypatch.setattr(research, "_case_law_last", {})
        self._run(research, monkeypatch, {"status": "error", "code": "auth_failed", "results": []})
        s = research.case_law_status()
        assert s["state"] == "refused" and "last_error_at" in s
        self._run(research, monkeypatch, {"status": "success", "results": []})
        s = research.case_law_status()
        assert s["state"] == "ok" and "last_ok_at" in s and "last_error_at" not in s

    def test_skipped_search_changes_nothing(self, research, monkeypatch):
        from backend.mcp_servers import indiankanoon_mcp as ik
        monkeypatch.setattr(ik, "INDIAN_KANOON_API_KEY", "test-token")
        monkeypatch.setattr(research, "_case_law_last", {"last_error": "error", "last_error_at": "t"})
        research.research_agent(make_state(user_query="x"))          # no search terms -> not searched
        assert research.case_law_status()["state"] == "error"
