"""
Run-state checkpointer: Postgres (durable reviews) or memory, data minimisation (finished
runs forgotten, reviews purged after retention), readiness, and a real Postgres round trip
that runs only when DATABASE_URL reaches a server (skipped otherwise).
"""
from datetime import datetime, timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from backend import pipeline
from backend.database.models import Approval
from backend.maintenance import purge
from tests.test_approval import mocked_agents  # noqa: F401  (fixture)
from tests.test_approval_api import client  # noqa: F401  (fixture)


class TestChoice:
    def test_memory(self):
        assert isinstance(pipeline.get_checkpointer("memory"), InMemorySaver)

    def test_unknown_kind_rejected(self):
        with pytest.raises(ValueError):
            pipeline.get_checkpointer("sqlite")

    def test_tests_use_memory(self):
        assert isinstance(pipeline.nyaymitra_graph.checkpointer, InMemorySaver)
        assert pipeline.checkpointer_status() == {"ok": True, "kind": "memory"}

    @pytest.mark.parametrize("url,expected", [
        ("postgresql://u:p@db:5432/n", "postgresql://u:p@db:5432/n"),
        ("postgresql+psycopg2://u:p@db/n", "postgresql://u:p@db/n"),
        ("postgres://u:p@db/n", "postgresql://u:p@db/n"),
    ])
    def test_psycopg_url(self, url, expected):
        assert pipeline._psycopg_url(url) == expected


class FakeSaver:
    def __init__(self, threads):
        self.threads = set(threads)
        self.deleted = []

    def get_tuple(self, config):
        return object() if config["configurable"]["thread_id"] in self.threads else None

    def delete_thread(self, run_id):
        self.threads.discard(run_id)
        self.deleted.append(run_id)


class TestPurgeReviewRuns:
    def _rows(self, client, now):
        uid = client.ids["associate"]
        db = client.Session()
        db.add_all([
            Approval(run_id="old-approved", requester_id=uid, status="approved",
                     created_at=now - timedelta(days=120), decided_at=now - timedelta(days=100)),
            Approval(run_id="old-pending", requester_id=uid, status="pending", created_at=now - timedelta(days=95)),
            Approval(run_id="recent", requester_id=uid, status="approved",
                     created_at=now - timedelta(days=100), decided_at=now - timedelta(days=5)),
        ])
        db.commit()
        db.close()

    def test_state_past_retention_deleted_and_pending_expired(self, client):
        now = datetime(2026, 12, 3)
        self._rows(client, now)
        saver = FakeSaver({"old-approved", "old-pending", "recent"})

        dry = purge(client.Session, query_log_days=90, audit_days=365, dry_run=True, now=now, checkpointer=saver)
        assert dry["review_runs"] == 2 and saver.deleted == []

        out = purge(client.Session, query_log_days=90, audit_days=365, now=now, checkpointer=saver)
        assert out["review_runs"] == 2
        assert sorted(saver.deleted) == ["old-approved", "old-pending"] and saver.threads == {"recent"}
        db = client.Session()
        status = {a.run_id: a.status for a in db.query(Approval).all()}
        db.close()
        assert status == {"old-approved": "approved", "old-pending": "expired", "recent": "approved"}
        # second run: nothing left to delete
        assert purge(client.Session, query_log_days=90, audit_days=365, now=now,
                     checkpointer=saver)["review_runs"] == 0

    def test_without_checkpointer_only_expires(self, client):
        now = datetime(2026, 12, 3)
        self._rows(client, now)
        assert purge(client.Session, query_log_days=90, audit_days=365, now=now)["review_runs"] == 0


def test_ready_reports_checkpointer(client):
    body = client.get("/ready").json()
    assert body["checks"]["checkpointer"] == {"ok": True, "kind": "memory"}


def _postgres_saver():
    saver = pipeline.get_checkpointer("postgres")
    try:
        with saver.conn.connection(timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception:
        saver.conn.close()
        return None
    return saver


def test_postgres_round_trip():
    """Paused run survives a 'restart' (new saver on the same database). Needs a reachable DATABASE_URL."""
    saver = _postgres_saver()
    if saver is None:
        pytest.skip("no PostgreSQL server reachable at DATABASE_URL")
    import uuid
    from langgraph.checkpoint.base import empty_checkpoint
    run_id = f"test-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": run_id, "checkpoint_ns": ""}}
    try:
        saver.setup()
        saver.put(config, empty_checkpoint(), {"source": "input", "step": -1}, {})
        restarted = pipeline.get_checkpointer("postgres")
        try:
            assert restarted.get_tuple(config) is not None
            restarted.delete_thread(run_id)
            assert restarted.get_tuple(config) is None
        finally:
            restarted.conn.close()
    finally:
        saver.delete_thread(run_id)
        saver.conn.close()


@pytest.mark.asyncio
async def test_postgres_review_survives_restart(mocked_agents, monkeypatch):  # noqa: F811
    """
    A real (mocked-LLM) run paused for review is stored in Postgres, resumed by a fresh
    graph + saver (as after a restart), and a run that needs no review leaves no state.
    Needs a reachable DATABASE_URL.
    """
    saver = _postgres_saver()
    if saver is None:
        pytest.skip("no PostgreSQL server reachable at DATABASE_URL")
    savers = [saver]
    try:
        saver.setup()
        monkeypatch.setattr(pipeline, "nyaymitra_graph", pipeline.build_graph(checkpointer=saver))
        mocked_agents(["research", "drafting"])
        paused = await pipeline.run_pipeline("draft a notice", "s", "u")
        assert paused["approval_status"] == "pending"

        restarted = pipeline.get_checkpointer("postgres")
        savers.append(restarted)
        monkeypatch.setattr(pipeline, "nyaymitra_graph", pipeline.build_graph(checkpointer=restarted))
        again = await pipeline.get_run(paused["run_id"])
        assert again["approval_status"] == "pending"
        assert again["draft_document"] == paused["draft_document"]
        assert (await pipeline.run_progress(paused["run_id"]))["status"] == "awaiting_approval"

        done = await pipeline.resume_pipeline(paused["run_id"], {"decision": "approved", "reviewer_id": "rev-1"})
        assert done["approval_status"] == "approved"

        mocked_agents(["research"])
        plain = await pipeline.run_pipeline("what is section 406", "s", "u")
        assert plain["approval_status"] != "pending"
        assert await pipeline.get_run(plain["run_id"]) is None      # forgotten, not stored
    finally:
        if "paused" in locals():
            saver.delete_thread(paused["run_id"])
        for s in savers:
            s.conn.close()
