"""
Hybrid RAG Pipeline - NyayMitra 2.0
Fixed: Canonical IDs — BM25 aur ChromaDB same IDs use karte hain.
Dense + Sparse search with RRF fusion + Cohere reranking.
"""
from typing import List, Dict, Any, Optional
import chromadb
from rank_bm25 import BM25Okapi
from backend.config import (
    EMBEDDING_MODEL, CHROMA_PERSIST_DIR,
    TOP_K_RESULTS, RERANK_TOP_K, COHERE_API_KEY, COHERE_RERANK_MODEL, RERANK_DISABLE_SECONDS,
    NEIGHBOUR_SECTIONS, NEIGHBOUR_SPAN, NEIGHBOUR_SPAN_TOP,
)
from backend.rag.metadata import DocMetadata
import cohere
import logging
import pickle
import os
import re
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

import numpy as np

logger = logging.getLogger("nyaymitra.rag")

# Bump when tokenize() changes: a cached BM25 index built with an older
# tokenizer is discarded and rebuilt from Chroma.
TOKENIZER_VERSION = 2
_TOKEN_RE = re.compile(r"[0-9a-z\u0900-\u097F]+")


WITHIN_ACT_CHUNKS = 25      # chunks per expected Act added to the list when Cohere did not rank (search)
# An expected Act with at most this many sections is also listed whole, by section title, when Cohere did not rank:
# SMA s.5 (notice of intended marriage) was in neither the RRF list nor the Act's best 25 chunks for "what is the
# first formal step?" (answer eval 2026-12-17); 16 of the 33 Acts have 60 sections or fewer
INDEX_MAX_SECTIONS = 60
_corpus_lock = threading.Lock()     # one build of the cached corpus list at a time (corpus_docs)


# Query vectors of the search running in this context (search / retrieve): the same query text was embedded
# once in `retrieve` and again for every expected Act in `retrieve_within`. Nothing is kept after the search.
_query_vectors: ContextVar[Optional[Dict[str, List[float]]]] = ContextVar("query_vectors", default=None)


def top_indices(scores, k: int) -> List[int]:
    """
    Positions of the k highest scores, highest first, equal scores in position order: the same list as
    sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:k] (Python's sort is stable, also
    with reverse), without sorting every chunk's score. Every score equal to the k-th highest is a
    candidate, so ties at the cut are decided by position exactly as the full sort does.
    """
    scores = np.asarray(scores, dtype=float)
    n = len(scores)
    if k <= 0 or n == 0:
        return []
    if k >= n:
        candidates = np.arange(n)
    else:
        candidates = np.flatnonzero(scores >= np.partition(scores, n - k)[n - k])
    ordered = candidates[np.lexsort((candidates, -scores[candidates]))]
    return ordered[:k].tolist()


def tokenize(text: str) -> List[str]:
    """
    BM25 tokens: lowercase runs of Latin letters/digits or Devanagari
    (incl. matras), so punctuation never sticks to words ("flat?" -> "flat",
    "498A," -> "498a").
    """
    return _TOKEN_RE.findall((text or "").lower())


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
_ORDER_RULE = re.compile(r"^Order ([IVXLC]+)(-?[A-Z]*) Rule (\d+)([A-Z]*)$")
_NUMBERED = re.compile(r"^(Article )?(\d+)([A-Z]*)$")


def _roman(s: str) -> int:
    total = 0
    for i, ch in enumerate(s):
        v = _ROMAN[ch]
        total += -v if i + 1 < len(s) and _ROMAN[s[i + 1]] > v else v
    return total


def section_key(label: str):
    """
    (group, sort key) for a section label in Act order: "48" < "48A" < "49"; CPC "Order XXXIX Rule 1"
    by Order (Roman) then Rule; Limitation "Article 12" a group of its own. Labels of other shapes
    (schedules) get group None: they have no neighbours.
    """
    m = _ORDER_RULE.match(label or "")
    if m:
        return "order", (_roman(m.group(1)), m.group(2), int(m.group(3)), m.group(4))
    m = _NUMBERED.match(label or "")
    if m:
        return ("article" if m.group(1) else "section"), (int(m.group(2)), m.group(3))
    return None, None


def filter_by_jurisdiction(docs: List[Dict], jurisdiction: str) -> List[Dict]:
    """
    State known (IN-XX): keep central (IN) docs and that state's docs only —
    never present another state's law. State unknown (IN): keep everything;
    state-specific docs are labelled downstream instead.
    """
    if not jurisdiction or jurisdiction == "IN":
        return docs
    allowed = {"IN", jurisdiction}
    return [d for d in docs if (d.get("metadata") or {}).get("jurisdiction", "IN") in allowed]


class HybridRAG:
    def __init__(self):
        # Embedding model (~0.5 GB) loads lazily on first use; the API warms it
        # up at startup (main.lifespan) so CLIs/imports don't pay for it.
        self._embedding_model = None
        self._model_lock = threading.Lock()
        self.chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
        self.cohere_client = cohere.Client(COHERE_API_KEY) if COHERE_API_KEY else None
        self.rerank_model = COHERE_RERANK_MODEL
        self._rerank_disabled_until = 0.0   # set after a failure; avoids a failing call per query
        self._rerank_last_error: Optional[Dict] = None   # {status, at} of the last failed rerank call
        self.rerank_fallbacks = 0           # searches answered in RRF order although Cohere is configured

        # ── CANONICAL ID FIX ──────────────────────────────────────────────────
        # BM25 aur ChromaDB same canonical IDs use karenge
        # bm25_id_map: {canonical_id -> index in bm25_docs list}
        # bm25_docs:   list of content strings (same order as IDs)
        self.bm25_index = None
        self.bm25_docs: List[str] = []
        self.bm25_id_map: Dict[str, int] = {}   # canonical_id → list index
        self.bm25_ids: List[str] = []            # list index → canonical_id
        self.bm25_metas: List[Dict] = []         # list index → metadata
        self._neighbours = None                  # section order per Act, built on first use
        self._corpus_cache = None                # corpus_docs() list + section index, built on first use

        self.collection = None
        self._init_collection()
        self._load_bm25_index()
        # BM25 must mirror Chroma; rebuild if cache missing or stale
        if self.collection.count() != len(self.bm25_ids):
            self.rebuild_bm25_from_chroma()

    @property
    def embedding_model(self):
        if self._embedding_model is None:
            with self._model_lock:
                if self._embedding_model is None:
                    # imported here: sentence_transformers pulls in torch (slow import)
                    from sentence_transformers import SentenceTransformer
                    logger.info("Loading embedding model %s", EMBEDDING_MODEL)
                    self._embedding_model = SentenceTransformer(EMBEDDING_MODEL)
        return self._embedding_model

    @embedding_model.setter
    def embedding_model(self, model) -> None:
        self._embedding_model = model

    def warm_up(self) -> None:
        """Load the embedding model now (call at service startup)."""
        self.get_embedding("warm up")

    def _init_collection(self):
        self.collection = self.chroma_client.get_or_create_collection(
            name="legal_corpus",
            metadata={
                "hnsw:space": "cosine",
                "hnsw:construction_ef": 200,
                "hnsw:M": 32,
                "hnsw:search_ef": 100
            }
        )

    # ── BM25 Persistence ──────────────────────────────────────────────────────

    def _bm25_cache_path(self) -> str:
        os.makedirs(CHROMA_PERSIST_DIR, exist_ok=True)
        return os.path.join(CHROMA_PERSIST_DIR, "bm25_index.pkl")

    def _save_bm25_index(self):
        """Persist BM25 index to disk so it survives restarts."""
        try:
            cache = {
                "index": self.bm25_index,
                "docs": self.bm25_docs,
                "id_map": self.bm25_id_map,
                "ids": self.bm25_ids,
                "metas": self.bm25_metas,
                "tokenizer": TOKENIZER_VERSION,
            }
            with open(self._bm25_cache_path(), "wb") as f:
                pickle.dump(cache, f)
            logger.info(f"BM25 index saved — {len(self.bm25_docs)} docs")
        except Exception as e:
            logger.warning(f"BM25 save failed: {e}")

    def _load_bm25_index(self):
        """Load BM25 index from disk if available."""
        path = self._bm25_cache_path()
        if not os.path.exists(path):
            return
        try:
            with open(path, "rb") as f:
                cache = pickle.load(f)
            if cache.get("tokenizer") != TOKENIZER_VERSION:
                logger.warning("Cached BM25 index uses an old tokenizer — will rebuild")
                return
            self.bm25_index = cache["index"]
            self.bm25_docs = cache["docs"]
            self.bm25_id_map = cache["id_map"]
            self.bm25_ids = cache["ids"]
            self.bm25_metas = cache.get("metas") or [{} for _ in self.bm25_ids]
            self._neighbours = None
            self._corpus_cache = None
            logger.info(f"BM25 index loaded from disk — {len(self.bm25_docs)} docs")
        except Exception as e:
            logger.warning(f"BM25 load failed: {e}")

    def build_bm25_index(self, docs: List[Dict]):
        """
        Build BM25 index using canonical IDs from document dicts.
        Each doc must have 'id' and 'content' fields (metadata optional).
        Replaces the whole index — pass the FULL corpus, not a batch.
        """
        self.bm25_docs = []
        self.bm25_id_map = {}
        self.bm25_ids = []
        self.bm25_metas = []
        self._neighbours = None
        self._corpus_cache = None

        for doc in docs:
            canonical_id = doc["id"]
            idx = len(self.bm25_docs)
            self.bm25_docs.append(doc["content"])
            self.bm25_metas.append(doc.get("metadata") or {})
            self.bm25_id_map[canonical_id] = idx
            self.bm25_ids.append(canonical_id)

        if self.bm25_docs:
            tokenized = [tokenize(d) for d in self.bm25_docs]
            self.bm25_index = BM25Okapi(tokenized)
        else:
            self.bm25_index = None
        self._save_bm25_index()
        logger.info(f"BM25 index built — {len(self.bm25_docs)} docs")

    def rebuild_bm25_from_chroma(self):
        """Rebuild BM25 from the full Chroma collection so both stay in sync."""
        data = self.collection.get(include=["documents", "metadatas"])
        metas = data.get("metadatas") or [{} for _ in data["ids"]]
        self.build_bm25_index([
            {"id": i, "content": c, "metadata": m or {}}
            for i, c, m in zip(data["ids"], data["documents"], metas)
        ])

    def corpus_docs(self) -> List[Dict]:
        """
        Every indexed chunk as {'id','content','metadata'} (in-memory BM25 copy, no DB call). Built once per
        index load: a question asked for it 6-7 times, a new list of ~12,000 dicts each time. A new list is
        returned each call (the chunk dicts are shared: read them, do not change them); it carries the
        section index that `provisions.section_chunks` uses instead of scanning every chunk.
        """
        from backend.rag.provisions import CorpusDocs, CorpusIndex
        src = (self.bm25_ids, self.bm25_docs, self.bm25_metas)
        cache = getattr(self, "_corpus_cache", None)
        if not self._corpus_cache_valid(cache, src):
            with _corpus_lock:
                cache = getattr(self, "_corpus_cache", None)
                if not self._corpus_cache_valid(cache, src):
                    docs = [{"id": i, "content": c, "metadata": m} for i, c, m in zip(*src)]
                    cache = (src, tuple(len(x) for x in src), docs, CorpusIndex(docs))
                    self._corpus_cache = cache
        return CorpusDocs(cache[2], cache[3])

    @staticmethod
    def _corpus_cache_valid(cache, src) -> bool:
        """The cache was built from these very lists (the index is replaced, never edited, on a reload)."""
        return (cache is not None and all(a is b for a, b in zip(cache[0], src))
                and cache[1] == tuple(len(x) for x in src))

    def warm_corpus(self) -> None:
        """Build the corpus list, its section index and the section order now (call at service startup)."""
        self.corpus_docs()
        self._section_order()

    # ── Neighbouring sections ─────────────────────────────────────────────────

    def _section_order(self):
        """({(act, section): first chunk}, {(act, section): (labels in Act order, position)})."""
        if self._neighbours is None:
            first: Dict[tuple, Dict] = {}
            groups: Dict[tuple, list] = {}
            for cid, content, meta in zip(self.bm25_ids, self.bm25_docs, self.bm25_metas):
                act, sec = meta.get("act"), meta.get("section")
                if meta.get("doc_type") != "statute_section" or not act or not sec:
                    continue
                group, key = section_key(sec)
                if group is None:
                    continue
                head = content.split("\n", 1)[0]
                if (act, sec) not in first:
                    groups.setdefault((act, group), []).append((key, sec))
                elif "(part 1/" not in head:
                    continue                      # keep the section's first part
                first[(act, sec)] = {"id": cid, "content": content, "metadata": meta}
            order = {}
            for (act, _), secs in groups.items():
                labels = [s for _, s in sorted(secs)]
                for i, s in enumerate(labels):
                    order[(act, s)] = (labels, i)
            self._neighbours = (first, order)
        return self._neighbours

    def act_index(self, acts: List[str], max_sections: int = INDEX_MAX_SECTIONS) -> List[Dict]:
        """
        The first part of every section of each of `acts` that has at most `max_sections` sections, in Act order,
        with source "index": the relevance check sees them by title only (schedules are left out).
        """
        first, order = self._section_order()
        out: List[Dict] = []
        for act in acts:
            lists = list({id(labels): labels for (a, _), (labels, _) in order.items() if a == act}.values())
            if not lists or sum(len(x) for x in lists) > max_sections:
                continue
            for labels in lists:
                for label in labels:
                    n = first[(act, label)]
                    out.append({"id": n["id"], "content": n["content"], "metadata": dict(n["metadata"]),
                                "source": "index"})
        return out

    def neighbour_sections(self, docs: List[Dict], width: int = NEIGHBOUR_SECTIONS,
                           span: int = NEIGHBOUR_SPAN, span_top: int = NEIGHBOUR_SPAN_TOP) -> List[Dict]:
        """
        Sections next to the statute sections in docs (same Act, in Act order; first part of each),
        leaving out those already in docs. An Act keeps related provisions together, so the section
        that governs an issue is often next to one the search found:
        - `width` on each side of every hit (golden set 2026-12-07: BNSS 47 next to 48, CPA 35);
        - every section between two of the first `span_top` hits of one Act at most `span` sections
          apart, which then likely share a chapter (IRC 70 between hits 67 and 75).
        """
        if (width <= 0 and span <= 0) or not docs:
            return []
        first, order = self._section_order()
        seen = {d["id"] for d in docs}
        out: List[Dict] = []
        tops: Dict[tuple, tuple] = {}

        def add(act: str, label: str) -> None:
            n = first[(act, label)]
            if n["id"] not in seen:
                seen.add(n["id"])
                out.append({"id": n["id"], "content": n["content"], "metadata": dict(n["metadata"]),
                            "source": "neighbour"})

        for rank, d in enumerate(docs):
            m = d.get("metadata") or {}
            hit = order.get((m.get("act"), m.get("section")))
            if not hit:
                continue
            labels, i = hit
            for j in range(max(0, i - max(width, 0)), min(len(labels), i + max(width, 0) + 1)):
                add(m["act"], labels[j])
            if rank < span_top:
                tops.setdefault((m["act"], id(labels)), (labels, set()))[1].add(i)

        if span > 0:
            for (act, _), (labels, positions) in tops.items():
                ordered = sorted(positions)
                for a, b in zip(ordered, ordered[1:]):
                    if b - a <= span:
                        for j in range(a + 1, b):
                            add(act, labels[j])
        return out

    # ── Embeddings ────────────────────────────────────────────────────────────

    def get_embedding(self, text: str) -> List[float]:
        memo = _query_vectors.get()
        if memo is not None and text in memo:
            return memo[text]
        vector = self.embedding_model.encode(text).tolist()
        if memo is not None:
            memo[text] = vector
        return vector

    @contextmanager
    def _same_search(self):
        """Within this block each query text is embedded once (see _query_vectors); nested blocks share it."""
        if _query_vectors.get() is not None:
            yield
            return
        token = _query_vectors.set({})
        try:
            yield
        finally:
            _query_vectors.reset(token)

    # ── Dense Search ──────────────────────────────────────────────────────────

    def dense_search(self, query: str, top_k: int = TOP_K_RESULTS) -> List[Dict]:
        """Semantic search using ChromaDB — returns canonical IDs."""
        query_embedding = self.get_embedding(query)
        count = self.collection.count()
        if count == 0:
            return []

        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=min(top_k, count)
        )

        docs = []
        if results and results["documents"]:
            for i, doc in enumerate(results["documents"][0]):
                canonical_id = results["ids"][0][i]   # ChromaDB stores canonical ID
                docs.append({
                    "id": canonical_id,                # ← canonical ID
                    "content": doc,
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "score": 1 - results["distances"][0][i] if results["distances"] else 0.5,
                    "source": "dense"
                })
        return docs

    # ── Sparse Search ─────────────────────────────────────────────────────────

    def sparse_search(self, query: str, top_k: int = TOP_K_RESULTS) -> List[Dict]:
        """
        BM25 keyword search — returns SAME canonical IDs as ChromaDB.
        Uses bm25_ids list to map index → canonical_id.
        """
        if not self.bm25_index or not self.bm25_docs:
            return []

        tokenized_query = tokenize(query)
        if not tokenized_query:
            return []
        scores = self.bm25_index.get_scores(tokenized_query)
        docs = []
        for idx in top_indices(scores, top_k):
            if scores[idx] > 0:
                canonical_id = self.bm25_ids[idx]     # ← canonical ID (not numeric!)
                docs.append({
                    "id": canonical_id,                # ← SAME canonical ID as ChromaDB
                    "content": self.bm25_docs[idx],
                    "metadata": self.bm25_metas[idx] if idx < len(self.bm25_metas) else {},
                    "score": float(scores[idx]),
                    "source": "sparse"
                })
        return docs

    # ── RRF Fusion ────────────────────────────────────────────────────────────

    def fuse(self, result_lists: List[List[Dict]], k: int = 60) -> List[Dict]:
        """
        Reciprocal Rank Fusion over any number of ranked lists (dense/sparse,
        per query). Canonical IDs let the same doc accumulate score across lists.
        """
        scores: Dict[str, float] = {}
        doc_map: Dict[str, Dict] = {}
        for results in result_lists:
            for rank, doc in enumerate(results):
                cid = doc["id"]
                scores[cid] = scores.get(cid, 0) + 1 / (rank + k)
                doc_map.setdefault(cid, doc)    # first occurrence (dense keeps distance score)

        fused = []
        for cid in sorted(scores, key=lambda x: scores[x], reverse=True):
            doc = doc_map[cid].copy()
            doc["rrf_score"] = round(scores[cid], 4)
            fused.append(doc)
        return fused

    def reciprocal_rank_fusion(
        self,
        dense_results: List[Dict],
        sparse_results: List[Dict],
        k: int = 60
    ) -> List[Dict]:
        """RRF of one dense + one sparse list (kept for callers/tests)."""
        return self.fuse([dense_results, sparse_results], k)

    def retrieve_within(self, queries: List[str], acts: List[str], top_k: int = TOP_K_RESULTS) -> List[Dict]:
        """Statute sections of the given corpus Acts only: dense + sparse per query, fused with RRF, per Act."""
        out: List[Dict] = []
        queries = [q for q in dict.fromkeys((q or "").strip() for q in queries) if q]
        if not self.bm25_index:
            return out
        rows_by_act: Dict[Any, List[int]] = {}
        for i, m in enumerate(self.bm25_metas or []):
            if m.get("doc_type") == "statute_section":
                rows_by_act.setdefault(m.get("act"), []).append(i)
        bm25_scores: Dict[str, Any] = {}       # per query, the same for every Act
        with self._same_search():               # each query embedded once, not once per Act
            for act in acts:
                rows = rows_by_act.get(act)
                if not rows:
                    continue
                lists = []
                for q in queries:
                    found = self.collection.query(query_embeddings=[self.get_embedding(q)], n_results=min(top_k, len(rows)),
                                                  where={"$and": [{"act": act}, {"doc_type": "statute_section"}]})
                    lists.append([{"id": i, "content": c, "metadata": m, "source": "dense"}
                                  for i, c, m in zip(found["ids"][0], found["documents"][0], found["metadatas"][0])])
                    if q not in bm25_scores:
                        bm25_scores[q] = np.asarray(self.bm25_index.get_scores(tokenize(q)), dtype=float)
                    scores = bm25_scores[q]
                    best = [rows[j] for j in top_indices(scores[rows], top_k)]
                    lists.append([{"id": self.bm25_ids[i], "content": self.bm25_docs[i], "metadata": self.bm25_metas[i],
                                   "source": "sparse"} for i in best if scores[i] > 0])
                out += self.fuse(lists)[:top_k]
        return out

    def retrieve(self, queries: List[str], top_k: int = TOP_K_RESULTS) -> List[Dict]:
        """Dense + sparse for each distinct query, all fused with RRF (no rerank/filter)."""
        seen, distinct = set(), []
        for q in queries:
            key = (q or "").strip().lower()
            if key and key not in seen:
                seen.add(key)
                distinct.append(q.strip())
        lists = []
        for q in distinct:
            lists.append(self.dense_search(q, top_k))
            lists.append(self.sparse_search(q, top_k))
        logger.info(f"Hybrid retrieval: queries={len(distinct)} lists={[len(x) for x in lists]}")
        return self.fuse(lists)

    # ── Reranking ─────────────────────────────────────────────────────────────

    def rerank(
        self,
        query: str,
        docs: List[Dict],
        top_k: int = RERANK_TOP_K
    ) -> List[Dict]:
        """
        Cohere reranking. On any failure (sunset model, quota, network) falls back
        to RRF order and skips Cohere for RERANK_DISABLE_SECONDS.
        """
        if not docs:
            return docs

        if self.cohere_client and time.monotonic() >= self._rerank_disabled_until:
            try:
                texts = [d["content"][:512] for d in docs]
                response = self.cohere_client.rerank(
                    query=query,
                    documents=texts,
                    top_n=min(top_k, len(docs)),
                    model=self.rerank_model,
                )
                reranked = []
                for r in response.results:
                    doc = docs[r.index].copy()
                    doc["rerank_score"] = round(r.relevance_score, 4)
                    reranked.append(doc)
                return reranked
            except Exception as e:
                self._rerank_disabled_until = time.monotonic() + RERANK_DISABLE_SECONDS
                status = getattr(e, "status_code", None)
                self._rerank_last_error = {"status": status, "at": time.time()}
                detail = getattr(e, "body", None) or str(e)
                logger.warning("Cohere rerank failed (model=%s, status=%s): %s — RRF order used, "
                               "rerank paused %.0fs", self.rerank_model, status,
                               str(detail)[:200], RERANK_DISABLE_SECONDS)

        if self.cohere_client:
            self.rerank_fallbacks += 1
        return docs[:top_k]

    def rerank_status(self) -> Dict:
        """
        Whether results are reranked right now (this process): "off" (no Cohere key), "ok", or "paused"
        after a failed call (e.g. 429 when a trial key's monthly or per-minute limit is used up; answers
        then use RRF order, lower quality). Shown to firm admins and in /ready so it is not silent.
        """
        if not self.cohere_client:
            return {"state": "off", "model": self.rerank_model}
        paused_for = max(0, round(self._rerank_disabled_until - time.monotonic()))
        err = self._rerank_last_error or {}
        return {
            "state": "paused" if paused_for else "ok",
            "model": self.rerank_model,
            "paused_for_seconds": paused_for,
            "last_error_status": err.get("status"),
            "last_error_at": (datetime.fromtimestamp(err["at"], timezone.utc).isoformat() if err.get("at") else None),
            "fallbacks_since_start": self.rerank_fallbacks,
        }

    # ── Main Search ───────────────────────────────────────────────────────────

    def search(
        self,
        query: str,
        legal_domain: Optional[str] = None,
        top_k: int = TOP_K_RESULTS,
        extra_queries: Optional[List[str]] = None,
        jurisdiction: str = "IN",
        rerank_query: Optional[str] = None,
        rerank_top_k: int = RERANK_TOP_K,
        unranked_top_k: Optional[int] = None,
        acts: Optional[List[str]] = None,
    ) -> List[Dict]:
        """
        Full hybrid search pipeline:
        1. Dense (ChromaDB) + sparse (BM25) for the query and any extra queries
           (e.g. an English rewrite of a Hindi/Hinglish query)
        2. RRF fusion across all lists (canonical IDs)
        3. Reranking (Cohere) against rerank_query (default: the original query). Research passes
           the question + English rewrite + statutory terms: on the answer-eval golden set that
           ranked the expected provision in the top 3 for 20/25 items vs 17/25 with the question
           alone (experiment 2026-12-07)
           The pool also holds the sections next to each statute hit (NEIGHBOUR_SECTIONS on each
           side) and those between close hits of one Act (NEIGHBOUR_SPAN): golden set 2026-12-07,
           top 3 for 22/25 items vs 20/25 without
        4. Domain filtering only when the rerank fell back to RRF order. After a rerank the
           orchestrator's domain label is not applied: it dropped the reranker's top hit when the
           label differed from the document's (golden set 2026-12-07: "property" question, CPC
           Order XXXIX Rule 1 tagged "civil"); with rerank-v5.0-pro and no filter 24/25 in the top 3

        unranked_top_k: for a caller that chooses from the list itself (research). When Cohere did not rank, it
        gets that many chunks in RRF order plus the best sections within `acts`, with no domain filter. With
        Cohere's monthly limit used up (2026-12-17) the expected provision was among the first 5 in only 32 of 48
        labelled questions, among the first 25 plus 12 within its own Act in 45.
        """
        with self._same_search():       # retrieve_within reuses the query vectors of retrieve
            return self._search(query, legal_domain, top_k, extra_queries, jurisdiction, rerank_query,
                                rerank_top_k, unranked_top_k, acts)

    def _search(self, query, legal_domain, top_k, extra_queries, jurisdiction, rerank_query, rerank_top_k,
                unranked_top_k, acts) -> List[Dict]:
        fused = self.retrieve([query] + list(extra_queries or []), top_k)
        fused = filter_by_jurisdiction(fused, jurisdiction)
        # Next to the fused hits in RRF order, so without Cohere the RRF top is unchanged
        fused += filter_by_jurisdiction(self.neighbour_sections(fused), jurisdiction)

        reranked = self.rerank(rerank_query or query, fused, top_k=rerank_top_k)
        was_reranked = bool(reranked) and "rerank_score" in reranked[0]

        if unranked_top_k and not was_reranked:
            wide = fused[:unranked_top_k]
            seen = {d["id"] for d in wide}
            within = self.retrieve_within([query] + list(extra_queries or []), acts or [], WITHIN_ACT_CHUNKS)
            listed = wide + [d for d in filter_by_jurisdiction(within, jurisdiction) if d["id"] not in seen]
            # every section of a small expected Act, by title, after the list (relevance.choose shows those not in it)
            ids = {d["id"] for d in listed}
            return listed + [d for d in filter_by_jurisdiction(self.act_index(acts or []), jurisdiction)
                             if d["id"] not in ids]

        if legal_domain and not was_reranked:
            filtered = [
                d for d in reranked
                if d.get("metadata", {}).get("domain", "") in [legal_domain, "general"]
            ]
            reranked = filtered if filtered else reranked

        return reranked

    # ── Add Documents ─────────────────────────────────────────────────────────

    def add_documents(self, documents: List[Dict]) -> Dict[str, int]:
        """
        Incremental, idempotent load into ChromaDB, then BM25 rebuilt from the full
        collection (same canonical IDs in both).
        - new IDs (new or edited text): embedded (only case that loads the model)
        - existing IDs: metadata updated in place, no re-embedding
        - existing IDs whose stored metadata has keys the new metadata lacks: re-inserted
          with their stored embedding (Chroma merges metadata on update)
        Each document must have: id (canonical, deterministic), content, metadata.
        """
        if not documents:
            return {"embedded": 0, "updated": 0, "reinserted": 0}

        by_id: Dict[str, Dict] = {}
        for doc in documents:
            if doc["id"] in by_id:
                continue  # duplicate within batch — Chroma rejects these
            # Validate against canonical schema — raises on bad corpus data
            meta = DocMetadata.model_validate(doc.get("metadata") or {}).to_chroma()
            by_id[doc["id"]] = {"content": doc["content"], "metadata": meta}

        ids = list(by_id)
        existing = self.collection.get(ids=ids, include=["metadatas", "embeddings"])
        stored = {i: (m or {}, e) for i, m, e in zip(
            existing["ids"], existing["metadatas"] or [], existing["embeddings"]
            if existing.get("embeddings") is not None else [None] * len(existing["ids"]))}

        new_ids = [i for i in ids if i not in stored]
        reinsert = [i for i in ids if i in stored and set(stored[i][0]) - set(by_id[i]["metadata"])]
        update = [i for i in ids if i in stored and i not in reinsert]

        if new_ids:
            vectors = self.embed_many([by_id[i]["content"] for i in new_ids])
            self._in_batches(self.collection.add,
                             ids=new_ids, documents=[by_id[i]["content"] for i in new_ids],
                             metadatas=[by_id[i]["metadata"] for i in new_ids], embeddings=vectors)
        if update:
            self._in_batches(self.collection.update, ids=update,
                             metadatas=[by_id[i]["metadata"] for i in update])
        if reinsert:
            vectors = [list(stored[i][1]) for i in reinsert]
            self._in_batches(self.collection.delete, ids=reinsert)
            self._in_batches(self.collection.add,
                             ids=reinsert, documents=[by_id[i]["content"] for i in reinsert],
                             metadatas=[by_id[i]["metadata"] for i in reinsert], embeddings=vectors)

        # BM25 mirrors the FULL collection, not just this batch
        self.rebuild_bm25_from_chroma()
        counts = {"embedded": len(new_ids), "updated": len(update), "reinserted": len(reinsert)}
        logger.info("Corpus load: %s — ChromaDB + BM25 in sync", counts)
        return counts

    # Chroma rejects writes above its max batch size (5461 with the bundled SQLite); the
    # corpus passed that in 2026-12 (5,900+ chunks), so every write goes in slices.
    WRITE_BATCH = 5000

    def _in_batches(self, op, **lists) -> None:
        """Call a Chroma write (add/update/delete) with parallel lists, WRITE_BATCH items at a time."""
        n = len(lists["ids"])
        for start in range(0, n, self.WRITE_BATCH):
            op(**{k: v[start:start + self.WRITE_BATCH] for k, v in lists.items()})

    def embed_many(self, texts: List[str], batch_size: int = 64) -> List[List[float]]:
        """Batch embedding (much faster than one call per document)."""
        return self.embedding_model.encode(texts, batch_size=batch_size, show_progress_bar=False).tolist()

    def delete_ids_not_in(self, keep_ids: List[str]) -> int:
        """Remove docs whose IDs aren't in keep_ids (stale/legacy). Returns count removed."""
        keep = set(keep_ids)
        existing = self.collection.get(include=[])["ids"]
        stale = [i for i in existing if i not in keep]
        if stale:
            self._in_batches(self.collection.delete, ids=stale)
            self.rebuild_bm25_from_chroma()
        return len(stale)

    def get_stats(self) -> Dict:
        """Get RAG statistics."""
        return {
            "chroma_count": self.collection.count(),
            "bm25_count": len(self.bm25_docs),
            "ids_in_sync": set(self.collection.get(include=[])["ids"]) == set(self.bm25_ids),
            "cohere_available": self.cohere_client is not None,
        }


# Singleton instance
hybrid_rag = HybridRAG()