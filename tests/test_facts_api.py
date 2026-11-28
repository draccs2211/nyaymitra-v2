"""
Facts sheet across messages via the API: session memory, case storage, editing.
SQLite in-memory DB, fake Redis, mocked LLMs — no paid APIs.
Run: pytest tests/test_facts_api.py -v
"""
import json

import pytest

from backend.agents import facts
from backend.database.models import Case
from backend.utils import cache
from tests.test_agent_outputs import fake_openai
from tests.test_approval import mocked_agents  # noqa: F401  (fixture)
from tests.test_approval_api import client  # noqa: F401  (fixture)
from tests.test_cache import DownRedis


@pytest.fixture
def facts_llm(monkeypatch):
    """Fake merge: keeps the current sheet and adds the newest message as one fact."""
    seen = []

    def answer(kw):
        user = kw["messages"][1]["content"]
        seen.append(user)
        sheet = json.loads(user.split("Current facts sheet:\n", 1)[1].split("\n\nNewest message:", 1)[0])
        message = user.split("Newest message:\n", 1)[1]
        sheet["items"].append({"category": "events", "text": message})
        return json.dumps({**sheet, "summary": "Matter so far", "changes": [f"Added: {message}"]})
    monkeypatch.setattr(facts, "OpenAI", fake_openai(answer))
    return seen


def ask(client, query, who="associate", **body):
    r = client.post("/api/query", json={"query": query, **body}, headers=client.headers_for(who))
    assert r.status_code == 200, r.text
    return r.json()


def texts(body):
    return [i["text"] for i in body["case_facts"]["items"]]


class TestSessionMemory:
    def test_follow_up_builds_on_previous_facts(self, client, mocked_agents, facts_llm):
        mocked_agents(["research"])
        first = ask(client, "Client fired without notice")
        assert first["facts_status"] == "updated"
        assert first["facts_changes"] == ["Added: Client fired without notice"]
        second = ask(client, "He worked 2 years", session_id=first["session_id"])
        assert texts(second) == ["Client fired without notice", "He worked 2 years"]
        assert "Client fired without notice" in facts_llm[-1]      # merge saw the earlier sheet

    def test_new_session_starts_empty(self, client, mocked_agents, facts_llm):
        mocked_agents(["research"])
        ask(client, "Client fired without notice")
        other = ask(client, "Landlord kept deposit")
        assert texts(other) == ["Landlord kept deposit"]

    def test_memory_survives_redis_outage(self, client, mocked_agents, facts_llm, monkeypatch):
        mocked_agents(["research"])
        monkeypatch.setattr(cache, "redis_client", DownRedis())
        monkeypatch.setattr(cache, "_redis_down_until", 0.0)
        first = ask(client, "Client fired without notice")
        second = ask(client, "He worked 2 years", session_id=first["session_id"])
        assert texts(second) == ["Client fired without notice", "He worked 2 years"]

    def test_delete_session_forgets(self, client, mocked_agents, facts_llm):
        mocked_agents(["research"])
        first = ask(client, "Client fired without notice")
        h = client.headers_for("associate")
        assert client.delete(f"/api/sessions/{first['session_id']}", headers=h).status_code == 204
        again = ask(client, "He worked 2 years", session_id=first["session_id"])
        assert texts(again) == ["He worked 2 years"]

    def test_edit_session_facts(self, client, mocked_agents, facts_llm):
        mocked_agents(["research"])
        first = ask(client, "Client fired without notice")
        h = client.headers_for("associate")
        edited = {"summary": "Dismissal", "items": [{"category": "dates", "text": "Joined 2022", "source": "lawyer"}]}
        r = client.put(f"/api/sessions/{first['session_id']}/facts", json=edited, headers=h)
        assert r.status_code == 200 and r.json()["items"][0]["source"] == "lawyer"
        nxt = ask(client, "He has a letter", session_id=first["session_id"])
        assert texts(nxt) == ["Joined 2022", "He has a letter"]
        # another user cannot edit it
        r = client.put(f"/api/sessions/{first['session_id']}/facts", json=edited, headers=client.headers_for("senior"))
        assert r.status_code == 404


class TestCaseFacts:
    def _case(self, client, who="associate"):
        r = client.post("/api/cases", json={"title": "Ramesh v Factory"}, headers=client.headers_for(who))
        return r.json()["id"]

    def test_facts_saved_on_case_and_reused_in_new_chat(self, client, mocked_agents, facts_llm):
        mocked_agents(["research"])
        case_id = self._case(client)
        ask(client, "Client fired without notice", case_id=case_id)
        h = client.headers_for("associate")
        saved = client.get(f"/api/cases/{case_id}/facts", headers=h).json()
        assert [i["text"] for i in saved["items"]] == ["Client fired without notice"]
        # a new chat (no session_id) on the same case continues from the saved sheet
        later = ask(client, "He worked 2 years", case_id=case_id)
        assert texts(later) == ["Client fired without notice", "He worked 2 years"]

    def test_lawyer_edit_replaces_case_sheet(self, client, mocked_agents, facts_llm):
        mocked_agents(["research"])
        case_id = self._case(client)
        h = client.headers_for("associate")
        body = {"summary": "", "items": [{"category": "Bogus", "text": "  Joined   2022 ", "source": "lawyer"},
                                         {"text": ""}]}
        r = client.put(f"/api/cases/{case_id}/facts", json=body, headers=h)
        assert r.status_code == 200
        assert r.json()["items"] == [{"category": "other", "text": "Joined 2022", "source": "lawyer"}]
        with client.Session() as db:
            assert db.get(Case, case_id).facts["items"][0]["text"] == "Joined 2022"

    def test_other_user_gets_404(self, client, mocked_agents, facts_llm):
        case_id = self._case(client)
        other = client.headers_for("senior")
        assert client.get(f"/api/cases/{case_id}/facts", headers=other).status_code == 404
        assert client.put(f"/api/cases/{case_id}/facts", json={"items": []}, headers=other).status_code == 404

    def test_query_cache_not_used_when_facts_exist(self, client, mocked_agents, facts_llm):
        mocked_agents(["research"])
        case_id = self._case(client)
        ask(client, "Client fired without notice", case_id=case_id)
        n = len(facts_llm)
        ask(client, "Client fired without notice", case_id=case_id)   # same text, but the case has facts
        assert len(facts_llm) == n + 1                                 # pipeline ran, not the cache
