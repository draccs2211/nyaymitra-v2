"""
Server settings for speed (2026-12-24): one read of a run's state, database pool for Postgres only,
a larger thread pool, lookups built at startup. No paid APIs.
Run: pytest tests/test_speed_settings.py -v
"""
import asyncio

from backend import pipeline
from backend.database.connection import engine_options


def test_get_run_reads_the_state_once(monkeypatch):
    reads = []
    real = pipeline.nyaymitra_graph.get_state
    monkeypatch.setattr(pipeline.nyaymitra_graph, "get_state", lambda config: reads.append(config) or real(config))
    assert asyncio.run(pipeline.get_run("no-such-run")) is None
    assert len(reads) == 1


def test_pool_options_for_postgres_only():
    pg = engine_options("postgresql://u:p@db/nyaymitra")
    assert pg["pool_pre_ping"] is True and pg["pool_size"] == 10 and pg["max_overflow"] == 20
    assert engine_options("postgresql+psycopg://u:p@db/n")["pool_pre_ping"] is True
    assert engine_options("sqlite:///./test.db") == {}
    assert engine_options("sqlite://") == {}


def test_thread_pool_and_warm_up_at_startup(monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main
    monkeypatch.setenv("WARM_UP_MODELS", "true")
    monkeypatch.setattr(main, "warm_up_lookups", lambda: warmed.append(1))
    from backend.rag.hybrid_search import hybrid_rag
    monkeypatch.setattr(hybrid_rag, "warm_up", lambda: None)
    warmed, workers = [], []

    @main.app.get("/__test_pool")
    async def pool():
        loop = asyncio.get_running_loop()
        workers.append(loop._default_executor._max_workers)
        return {}
    try:
        with TestClient(main.app) as client:
            client.get("/__test_pool")
    finally:
        main.app.router.routes[:] = [r for r in main.app.router.routes if getattr(r, "path", "") != "/__test_pool"]
    assert warmed == [1] and workers == [main.API_THREADS] and main.API_THREADS >= 32


def test_warm_up_lookups_builds_the_caches(monkeypatch):
    from backend import main, versioning
    from backend.rag.hybrid_search import hybrid_rag
    versioning.reset_corpus_fingerprint()
    main.warm_up_lookups()
    assert hybrid_rag._corpus_cache is not None and hybrid_rag._neighbours is not None
    assert versioning._corpus_cache["value"] and versioning.code_fingerprint.cache_info().currsize == 1
