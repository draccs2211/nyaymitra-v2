"""
Search inside ONE case's files (never across cases or firms).

Index (built when a file is processed, rebuilt for a page the lawyer corrects): each page's
text is split into overlapping spans; each span's embedding (the same multilingual model as
the legal corpus) is stored encrypted in case_file_chunks. Text is not duplicated: spans
point into the encrypted page text.

search_case(): BM25 + embedding similarity over the case's spans for several queries
(question, English rewrite, statutory terms, facts summary), fused by reciprocal rank.
Spans with no word overlap and low similarity are left out, so an unrelated file is not
put in front of the model.
"""
import logging
from typing import Dict, List, Optional, Sequence

import numpy as np
from rank_bm25 import BM25Okapi
from sqlalchemy.orm import Session

from backend.database.models import CaseFile, CaseFileChunk, CaseFilePage
from backend.rag.hybrid_search import tokenize
from backend.utils import file_store

logger = logging.getLogger("nyaymitra.case_files")

CHUNK_CHARS = 700
CHUNK_OVERLAP = 120
MIN_SIMILARITY = 0.30          # cosine; below this a span counts only if BM25 matches words
RRF_K = 60


def _content_tokens(tokens) -> set:
    """Tokens that make a word match meaningful: numbers, or words of 5+ characters
    (short function words like "the", "of", "का", "में" match almost every passage)."""
    return {t for t in tokens if len(t) >= 5 or any(ch.isdigit() for ch in t)}


def chunk_spans(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> List[tuple]:
    """(start, end) spans of about `size` characters, cut at whitespace, overlapping."""
    text = text or ""
    n = len(text)
    if not text.strip():
        return []
    spans, start = [], 0
    while start < n:
        end = min(n, start + size)
        if end < n:
            cut = text.rfind(" ", start + size // 2, end)
            cut = max(cut, text.rfind("\n", start + size // 2, end))
            if cut > start:
                end = cut
        if text[start:end].strip():
            spans.append((start, end))
        if end >= n:
            break
        nxt = end - overlap
        if nxt <= start:
            nxt = end
        while nxt < end and not text[nxt - 1].isspace():   # start a span at a word boundary
            nxt += 1
        start = nxt
    return spans


def _embed(texts: List[str]) -> Optional[List[List[float]]]:
    if not texts:
        return []
    try:
        from backend.rag.hybrid_search import hybrid_rag
        return hybrid_rag.embed_many(texts)
    except Exception as e:                         # model missing/offline: BM25 still works
        logger.warning("Case file embedding unavailable: %s", type(e).__name__)
        return None


def _vec_enc(vec) -> str:
    return file_store.encrypt_bytes(np.asarray(vec, dtype=np.float32).tobytes()).decode("ascii")


def _vec_dec(token: str) -> np.ndarray:
    return np.frombuffer(file_store.decrypt_bytes(token.encode("ascii")), dtype=np.float32)


def index_page(db: Session, file_id: str, page: CaseFilePage, text: Optional[str] = None) -> int:
    """(Re)build the spans of one page. Does not commit. Returns the number of spans."""
    db.query(CaseFileChunk).filter(CaseFileChunk.file_id == file_id,
                                   CaseFileChunk.page_no == page.page_no).delete()
    text = page.text if text is None else text
    spans = chunk_spans(text)
    vectors = _embed([text[a:b] for a, b in spans]) or [None] * len(spans)
    for (a, b), vec in zip(spans, vectors):
        db.add(CaseFileChunk(file_id=file_id, page_no=page.page_no, start_char=a, end_char=b,
                             embedding_enc=_vec_enc(vec) if vec is not None else None))
    return len(spans)


def index_file(db: Session, f: CaseFile, texts: Dict[int, str]) -> int:
    """Spans for every page of a file (texts = page_no -> plain text). Does not commit."""
    db.query(CaseFileChunk).filter(CaseFileChunk.file_id == f.id).delete()
    items = [(page_no, a, b, text[a:b]) for page_no, text in sorted(texts.items())
             for a, b in chunk_spans(text)]
    vectors = _embed([t for *_, t in items]) or [None] * len(items)
    for (page_no, a, b, _), vec in zip(items, vectors):
        db.add(CaseFileChunk(file_id=f.id, page_no=page_no, start_char=a, end_char=b,
                             embedding_enc=_vec_enc(vec) if vec is not None else None))
    return len(items)


def page_ref(name: str, media_type: str, page_no: int) -> str:
    """How a page is cited: "FIR.pdf, p.2" (PDF) or the file name (photo)."""
    return f"{name}, p.{page_no}" if media_type == "application/pdf" else name


def search_case(db: Session, case_id: str, user_id: str, queries: Sequence[str],
                k: int = 3, max_chars: int = 600) -> List[dict]:
    """
    The k most relevant passages of the case's ready files:
    [{"ref": "FIR.pdf, p.2", "file_id", "page_no", "text"}]. Only the case creator's files.
    """
    queries = [q for q in dict.fromkeys(q.strip() for q in queries if q and q.strip())]
    if not queries or not case_id or not user_id:
        return []
    files = {f.id: f for f in db.query(CaseFile).filter(
        CaseFile.case_id == case_id, CaseFile.user_id == user_id, CaseFile.status == "ready").all()}
    if not files:
        return []
    chunks = db.query(CaseFileChunk).filter(CaseFileChunk.file_id.in_(list(files))) \
        .order_by(CaseFileChunk.file_id, CaseFileChunk.page_no, CaseFileChunk.start_char).all()
    if not chunks:
        return []
    page_text: Dict[tuple, str] = {}
    for p in db.query(CaseFilePage).filter(CaseFilePage.file_id.in_(list(files))).all():
        page_text[(p.file_id, p.page_no)] = p.text
    texts = [page_text.get((c.file_id, c.page_no), "")[c.start_char:c.end_char] for c in chunks]

    # word overlap (BM25), one ranking per query
    tokenized = [tokenize(t) or ["_"] for t in texts]
    bm25 = BM25Okapi(tokenized)
    rankings, word_hit = [], np.zeros(len(chunks), dtype=bool)
    for q in queries:
        qt = tokenize(q)
        if not qt:
            continue
        scores = np.asarray(bm25.get_scores(qt))
        content = _content_tokens(qt)
        overlap = np.array([bool(content & set(toks)) for toks in tokenized])
        word_hit |= overlap
        rankings.append([i for i in np.argsort(-scores) if overlap[i]])

    # meaning (embeddings), one ranking per query
    similar = np.zeros(len(chunks), dtype=bool)
    have = [i for i, c in enumerate(chunks) if c.embedding_enc]
    qvecs = _embed(queries) if have else None
    if qvecs:
        mat = np.stack([_vec_dec(chunks[i].embedding_enc) for i in have])
        mat = mat / (np.linalg.norm(mat, axis=1, keepdims=True) + 1e-9)
        for qv in qvecs:
            qv = np.asarray(qv, dtype=np.float32)
            sims = mat @ (qv / (np.linalg.norm(qv) + 1e-9))
            for j, s in zip(have, sims):
                if s >= MIN_SIMILARITY:
                    similar[j] = True
            rankings.append([have[j] for j in np.argsort(-sims) if sims[j] >= MIN_SIMILARITY])

    fused: Dict[int, float] = {}
    for ranking in rankings:
        for rank, i in enumerate(ranking):
            fused[int(i)] = fused.get(int(i), 0.0) + 1.0 / (RRF_K + rank + 1)
    best = sorted((i for i in fused if word_hit[i] or similar[i]), key=lambda i: -fused[i])[:k]
    out = []
    for i in best:
        c, f = chunks[i], files[chunks[i].file_id]
        name = file_store.decrypt_text(f.name_enc)
        out.append({"ref": page_ref(name, f.media_type, c.page_no), "file_id": f.id, "page_no": c.page_no,
                    "text": " ".join(texts[i].split())[:max_chars]})
    return out
