"""
Version fingerprints for cache keys (CLAUDE.md issue #11).

A cached answer is only valid for the prompts/model, the code and retrieval settings, and
the corpus that produced it. All are derived automatically, so changing a prompt, editing an
agent or the retriever, switching the rerank model or reloading the corpus invalidates old
cached answers without any manual version bump.
"""
import hashlib
import importlib
import inspect
import threading
import time
from functools import lru_cache

from backend.config import LLM_MODEL

_CORPUS_TTL = 60.0

_lock = threading.Lock()
_corpus_cache = {"value": None, "at": 0.0}


def _sha(*parts: str, n: int = 12) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:n]


# Modules whose code shapes a /api/query answer. Not only prompts: e.g. the rerank query, the
# neighbouring sections and the Hindi urgent alert (2026-12-07) changed answers in code.
ANSWER_MODULES = (
    "backend.pipeline",
    "backend.agents.guardian", "backend.agents.orchestrator", "backend.agents.facts",
    "backend.agents.overview", "backend.agents.conversation", "backend.agents.research",
    "backend.agents.relevance", "backend.agents.doc_guard", "backend.agents.analysis", "backend.agents.drafting",
    "backend.agents.referral", "backend.agents.verification",
    "backend.rag.hybrid_search", "backend.rag.provisions", "backend.utils.citations", "backend.utils.arithmetic",
    "backend.utils.dates", "backend.utils.sources",
)


@lru_cache(maxsize=1)
def code_fingerprint() -> str:
    """Hash of the source of ANSWER_MODULES (read once per process: code changes need a restart)."""
    parts = []
    for name in ANSWER_MODULES:
        try:
            parts.append(inspect.getsource(importlib.import_module(name)))
        except (OSError, TypeError):            # no source (e.g. bytecode-only install)
            parts.append(f"{name}:no-source")
    return _sha(*parts)


def retrieval_settings() -> tuple:
    """Settings that change which documents an answer is built from."""
    from backend import config
    return (config.COHERE_RERANK_MODEL, config.TOP_K_RESULTS, config.RERANK_TOP_K,
            config.NEIGHBOUR_SECTIONS, config.NEIGHBOUR_SPAN, config.NEIGHBOUR_SPAN_TOP,
            config.EMBEDDING_MODEL)


def pipeline_fingerprint() -> str:
    """Hash of every agent prompt + model name + answer code + retrieval settings."""
    from backend.agents import analysis, drafting, guardian, orchestrator
    return _sha(
        LLM_MODEL,
        guardian.GUARDIAN_PROMPT,
        orchestrator.CLASSIFICATION_PROMPT,
        analysis.SYSTEM_PROMPT,
        drafting.EXTRACTION_PROMPT,
        drafting.DRAFTING_PROMPT,
        drafting.REVISION_PROMPT,
        code_fingerprint(),
        *(str(v) for v in retrieval_settings()),
    )


def corpus_fingerprint() -> str:
    """Hash of the sorted canonical doc IDs (content hashes). Cached briefly."""
    now = time.monotonic()
    with _lock:
        if _corpus_cache["value"] and now - _corpus_cache["at"] < _CORPUS_TTL:
            return _corpus_cache["value"]
    from backend.rag.hybrid_search import hybrid_rag
    try:
        ids = sorted(hybrid_rag.collection.get(include=[])["ids"])
        value = _sha(*ids)
    except Exception:
        value = "unknown"
    with _lock:
        _corpus_cache.update(value=value, at=now)
    return value


def reset_corpus_fingerprint() -> None:
    with _lock:
        _corpus_cache.update(value=None, at=0.0)


def cache_version() -> str:
    return f"p{pipeline_fingerprint()}-c{corpus_fingerprint()}"
