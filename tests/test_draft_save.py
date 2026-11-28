"""
Filled draft blanks are saved and become the approved document.
SQLite in-memory DB, fake Redis, mocked LLMs — no paid APIs.
Run: pytest tests/test_draft_save.py -v
"""
from backend.database.models import Document
from tests.test_approval import mocked_agents  # noqa: F401  (fixture)
from tests.test_approval_api import ask, client, decide  # noqa: F401  (fixtures/helpers)


def pending_run(client, who="associate"):
    body = ask(client, who)
    assert body["approval_status"] == "pending" and body["has_document"]
    return body


def documents(client, run_id):
    with client.Session() as db:
        return [(d.status, d.content_english, d.content_hindi)
                for d in db.query(Document).filter(Document.run_id == run_id).all()]


def save(client, who, run_id, **body):
    return client.put(f"/api/approvals/{run_id}/draft", json=body, headers=client.headers_for(who))


class TestSaveDraft:
    def test_requester_saves_filled_draft(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        body = pending_run(client)
        r = save(client, "associate", body["run_id"], document_english="EN filled", document_hindi="HI भरा")
        assert r.status_code == 200 and r.json()["status"] == "draft"
        assert documents(client, body["run_id"]) == [("draft", "EN filled", "HI भरा")]
        # saving again updates the same document; omitted language is kept
        save(client, "associate", body["run_id"], document_english="EN filled v2")
        assert documents(client, body["run_id"]) == [("draft", "EN filled v2", "HI भरा")]

    def test_reviewer_sees_saved_draft(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        run_id = pending_run(client)["run_id"]
        save(client, "associate", run_id, document_english="EN filled")
        seen = client.get(f"/api/approvals/{run_id}", headers=client.headers_for("senior")).json()
        assert seen["document_english"] == "EN filled"

    def test_outsiders_cannot_save(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        run_id = pending_run(client)["run_id"]
        assert save(client, "associate2", run_id, document_english="x").status_code == 404
        assert save(client, "other_senior", run_id, document_english="x").status_code == 404
        assert documents(client, run_id) == []

    def test_cannot_save_after_decision(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        run_id = pending_run(client)["run_id"]
        assert decide(client, "senior", run_id).status_code == 200
        assert save(client, "associate", run_id, document_english="late").status_code == 409

    def test_too_long_is_rejected(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        run_id = pending_run(client)["run_id"]
        assert save(client, "associate", run_id, document_english="x" * 50_001).status_code == 422


class TestApproveWithFilledDraft:
    def test_saved_draft_becomes_final(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        run_id = pending_run(client)["run_id"]
        save(client, "associate", run_id, document_english="EN filled", document_hindi="HI भरा")
        r = decide(client, "senior", run_id)
        assert r.status_code == 200
        assert r.json()["document_english"] == "EN filled"
        assert documents(client, run_id) == [("final", "EN filled", "HI भरा")]

    def test_reviewer_edit_wins_over_saved(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        run_id = pending_run(client)["run_id"]
        save(client, "associate", run_id, document_english="EN filled", document_hindi="HI भरा")
        r = decide(client, "senior", run_id, edited_document_english="EN reviewer")
        assert r.status_code == 200
        assert documents(client, run_id) == [("final", "EN reviewer", "HI भरा")]

    def test_approve_without_save_keeps_generated(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        body = pending_run(client)
        assert decide(client, "senior", body["run_id"]).status_code == 200
        assert documents(client, body["run_id"]) == [("final", body["document_english"], body["document_hindi"])]

    def test_reject_keeps_saved_text_and_refuses_edits(self, client, mocked_agents):
        mocked_agents(["research", "drafting"])
        run_id = pending_run(client)["run_id"]
        save(client, "associate", run_id, document_english="EN filled")
        bad = decide(client, "senior", run_id, decision="rejected", notes="wrong party",
                     edited_document_english="x")
        assert bad.status_code == 422
        assert decide(client, "senior", run_id, decision="rejected", notes="wrong party").status_code == 200
        [(status, en, _)] = documents(client, run_id)
        assert status == "rejected" and en == "EN filled"
