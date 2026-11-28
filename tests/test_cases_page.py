"""
Cases page API: list with counts, full case detail, editing title/notes/status.
SQLite in-memory DB, fake Redis, mocked LLMs — no paid APIs.
Run: pytest tests/test_cases_page.py -v
"""
from backend import main
from tests.test_approval import mocked_agents  # noqa: F401  (fixture)
from tests.test_approval_api import client, decide  # noqa: F401  (fixtures/helpers)


def new_case(client, title="Ramesh v Factory", who="associate"):
    r = client.post("/api/cases", json={"title": title}, headers=client.headers_for(who))
    assert r.status_code == 200
    return r.json()["id"]


def ask(client, query, case_id, who="associate"):
    r = client.post("/api/query", json={"query": query, "case_id": case_id}, headers=client.headers_for(who))
    assert r.status_code == 200, r.text
    return r.json()


class TestCaseList:
    def test_counts_and_status_filter(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        a = new_case(client, "Alpha")
        new_case(client, "Beta")
        run_id = ask(client, "Draft legal notice to landlord", a)["run_id"]
        assert decide(client, "senior", run_id).status_code == 200
        h = client.headers_for("associate")
        rows = {r["title"]: r for r in client.get("/api/cases", headers=h).json()}
        assert rows["Alpha"]["query_count"] == 1 and rows["Alpha"]["document_count"] == 1
        assert rows["Beta"]["query_count"] == 0 and rows["Beta"]["last_activity"]
        client.patch(f"/api/cases/{a}", json={"status": "closed"}, headers=h)
        assert [r["title"] for r in client.get("/api/cases?status=active", headers=h).json()] == ["Beta"]
        assert [r["title"] for r in client.get("/api/cases?status=closed", headers=h).json()] == ["Alpha"]

    def test_only_own_cases(self, client):
        new_case(client, "Mine")
        assert client.get("/api/cases", headers=client.headers_for("senior")).json() == []


class TestCaseDetail:
    def test_detail_has_documents_reviews_questions(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        case_id = new_case(client)
        run_id = ask(client, "Draft legal notice to landlord", case_id)["run_id"]
        client.put(f"/api/approvals/{run_id}/draft", json={"document_english": "EN filled"},
                   headers=client.headers_for("associate"))
        assert decide(client, "senior", run_id).status_code == 200
        d = client.get(f"/api/cases/{case_id}", headers=client.headers_for("associate")).json()
        assert d["title"] == "Ramesh v Factory"
        assert [(x["status"], x["content_english"]) for x in d["documents"]] == [("final", "EN filled")]
        assert [(r["run_id"], r["status"]) for r in d["reviews"]] == [(run_id, "approved")]
        assert len(d["questions"]) == 1
        assert set(d["facts"]) == {"summary", "items"}

    def test_question_text_hidden_unless_stored(self, client, mocked_agents, monkeypatch):
        mocked_agents(["research"])
        case_id = new_case(client)
        ask(client, "What is section 406?", case_id)
        h = client.headers_for("associate")
        d = client.get(f"/api/cases/{case_id}", headers=h).json()
        assert d["query_text_stored"] is False and d["questions"][0]["query"] is None
        monkeypatch.setattr(main, "STORE_QUERY_TEXT", True)
        ask(client, "Explain section 420", case_id)
        d = client.get(f"/api/cases/{case_id}", headers=h).json()
        assert d["questions"][0]["query"] == "Explain section 420"

    def test_other_user_gets_404(self, client):
        case_id = new_case(client)
        other = client.headers_for("senior")
        assert client.get(f"/api/cases/{case_id}", headers=other).status_code == 404
        assert client.patch(f"/api/cases/{case_id}", json={"title": "x"}, headers=other).status_code == 404


class TestUpdateCase:
    def test_edit_fields(self, client):
        case_id = new_case(client)
        h = client.headers_for("associate")
        r = client.patch(f"/api/cases/{case_id}", json={"title": "  Ramesh Kumar v ABC  ", "notes": "Hearing 5 Dec"},
                         headers=h)
        assert r.status_code == 200
        assert r.json()["title"] == "Ramesh Kumar v ABC" and r.json()["notes"] == "Hearing 5 Dec"
        assert r.json()["status"] == "active"                     # untouched

    def test_invalid_values(self, client):
        case_id = new_case(client)
        h = client.headers_for("associate")
        assert client.patch(f"/api/cases/{case_id}", json={"status": "won"}, headers=h).status_code == 422
        assert client.patch(f"/api/cases/{case_id}", json={"title": "   "}, headers=h).status_code == 422
