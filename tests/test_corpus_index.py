"""
Speed-ups that must not change any result (2026-12-24): the cached corpus list with its section index,
the top-k of BM25 scores without a full sort, one embedding and one BM25 scoring per query in
retrieve_within. No paid APIs, no Chroma, no model: a HybridRAG with an in-memory BM25 copy only.
Run: pytest tests/test_corpus_index.py -v
"""
import random

import numpy as np

from backend.rag import provisions as P
from backend.rag.hybrid_search import HybridRAG, top_indices

BNS = "The Bharatiya Nyaya Sanhita, 2023"
COI = "The Constitution of India"
CPC = "The Code of Civil Procedure, 1908"


def _doc(cid, act, section, part="", doc_type="statute_section"):
    head = f"{act} — Section {section}: title" + (f" (part {part})" if part else "")
    meta = {"doc_type": doc_type, "section": section}
    if act is not None:
        meta["act"] = act
    return {"id": cid, "content": head + f"\ntext {cid}", "metadata": meta}


DOCS = [
    _doc("a", BNS, "303", "2/3"), _doc("b", BNS, "303", "1/3"), _doc("c", BNS, "303", "3/3"),
    _doc("d", BNS, "103"), _doc("e", BNS, "Section 103", doc_type="legal_guidance"),
    _doc("f", COI, "Article 21"), _doc("g", COI, "Article 21A"), _doc("h", CPC, "Order XXXIX Rule 1"),
    _doc("i", None, "5"), _doc("j", "", "5"), _doc("k", BNS, ""),
    {"id": "l", "content": "no metadata"}, {"id": "m", "content": "none", "metadata": None},
    _doc("n", BNS, "303", "2/3"),           # a second chunk with the same part number: corpus order kept
]


def _rag(docs):
    rag = HybridRAG.__new__(HybridRAG)
    rag.bm25_ids = [d["id"] for d in docs]
    rag.bm25_docs = [d["content"] for d in docs]
    rag.bm25_metas = [d.get("metadata") for d in docs]
    rag._neighbours = None
    return rag


def _ids(docs):
    return [d["id"] for d in docs]


def test_section_index_gives_what_the_scan_gives():
    rag = _rag([d for d in DOCS if d.get("metadata")])
    corpus = rag.corpus_docs()
    plain = list(corpus)                         # a plain list: the old scan
    assert isinstance(corpus, P.CorpusDocs) and not isinstance(plain, P.CorpusDocs)
    keys = {((d["metadata"] or {}).get("act"), P.normalize_section((d["metadata"] or {}).get("section", "")))
            for d in corpus} | {(BNS, "999"), ("Unknown Act", "303"), (None, "5"), ("", "5"), (BNS, "")}
    for act, section in keys:
        assert _ids(P.section_chunks(act, section, corpus)) == _ids(P.section_chunks(act, section, plain)), (act, section)
    assert _ids(P.section_chunks(BNS, "303", corpus)) == ["b", "a", "n", "c"]
    # the caller gets its own list: changing it does not change the index
    P.section_chunks(BNS, "303", corpus).clear()
    assert len(P.section_chunks(BNS, "303", corpus)) == 4


def test_lookups_over_the_corpus_unchanged():
    rag = _rag([d for d in DOCS if d.get("metadata")])
    corpus, plain = rag.corpus_docs(), list(rag.corpus_docs())
    cited = [{"act": "Bharatiya Nyaya Sanhita 2023", "section": "BNS 303"}, {"act": "Constitution of India", "section": "21"},
             {"act": "Code of Civil Procedure, 1908", "section": "Order 39 Rule 1"}, {"act": "Trade Marks Act", "section": "2"}]
    assert P.lookup_cited(cited, corpus) == P.lookup_cited(cited, plain)
    names = [BNS, "Constitution of India", "The Code of Civil Procedure", "Trade Marks Act, 1999"]
    assert P.acts_in_library(names, corpus) == P.acts_in_library(names, plain)
    shown = P.section_chunks(BNS, "303", corpus)[:1]
    assert P.whole_sections(shown, corpus) == P.whole_sections(shown, plain)
    assert P.referenced_sections(shown, corpus) == P.referenced_sections(shown, plain)


def test_a_random_corpus_scan_and_index_agree():
    rnd = random.Random(7)
    acts = [BNS, COI, CPC, None, ""]
    sections = ["1", "2", "2A", "Section 2", "s. 2", "Article 2", "Order IX Rule 1", "Order 9 Rule 1", "", "Schedule"]
    docs = []
    for n in range(400):
        total = rnd.randint(1, 4)
        docs.append(_doc(f"x{n}", rnd.choice(acts), rnd.choice(sections),
                         rnd.choice(["", f"{rnd.randint(1, total)}/{total}"]), rnd.choice(["statute_section", "act"])))
    corpus = _rag(docs).corpus_docs()
    plain = list(corpus)
    for act in acts + ["missing"]:
        for section in {P.normalize_section(s) for s in sections}:
            assert _ids(P.section_chunks(act, section, corpus)) == _ids(P.section_chunks(act, section, plain))


def test_cache_follows_the_index():
    rag = _rag(DOCS[:4])
    first = rag.corpus_docs()
    assert rag.corpus_docs()[0] is first[0]                  # built once
    assert rag.corpus_docs() is not first                    # a new list each call
    rag.bm25_ids, rag.bm25_docs, rag.bm25_metas = (["z"], ["BNS — Section 1: x\ntext"],
                                                   [{"act": BNS, "section": "1", "doc_type": "statute_section"}])
    assert _ids(rag.corpus_docs()) == ["z"]                   # reloaded index: rebuilt
    assert _ids(P.section_chunks(BNS, "1", rag.corpus_docs())) == ["z"]
    rag.bm25_ids.append("y"); rag.bm25_docs.append("y"); rag.bm25_metas.append({})
    assert _ids(rag.corpus_docs()) == ["z", "y"]              # grown in place: rebuilt too


def test_a_changed_list_is_scanned():
    corpus = _rag(DOCS[:4]).corpus_docs()
    corpus.append(_doc("new", BNS, "303", "4/4"))
    assert _ids(P.section_chunks(BNS, "303", corpus)) == ["b", "a", "c", "new"]   # index no longer matches: scan
    assert _ids(P.section_chunks(BNS, "303", corpus[:2])) == ["b", "a"]           # a slice is a plain list


def test_top_indices_is_the_stable_full_sort():
    rnd = random.Random(3)
    for _ in range(300):
        n = rnd.randint(0, 60)
        scores = np.array([rnd.choice([0.0, 0.5, 1.0, 1.0, 2.25, rnd.random()]) for _ in range(n)])
        for k in (0, 1, 3, 10, n, n + 5):
            want = sorted(range(n), key=lambda i: scores[i], reverse=True)[:k]
            assert top_indices(scores, k) == want


class _Model:
    def __init__(self):
        self.calls = []

    def encode(self, text):
        self.calls.append(text)
        return np.array([float(len(text)), 1.0])


class _Collection:
    def __init__(self, rag):
        self.rag = rag

    def query(self, query_embeddings, n_results, where):
        act = where["$and"][0]["act"]
        rows = [i for i, m in enumerate(self.rag.bm25_metas) if m.get("act") == act][:n_results]
        return {"ids": [[self.rag.bm25_ids[i] for i in rows]], "documents": [[self.rag.bm25_docs[i] for i in rows]],
                "metadatas": [[self.rag.bm25_metas[i] for i in rows]]}


def test_retrieve_within_embeds_and_scores_each_query_once():
    from rank_bm25 import BM25Okapi
    from backend.rag.hybrid_search import tokenize
    docs = [_doc(f"{a[4:7]}{s}", a, s) for a in (BNS, CPC, COI) for s in ("1", "2", "3")]
    docs[0]["content"] += " theft dishonestly movable property"
    docs[4]["content"] += " injunction property"
    rag = _rag(docs)
    rag.bm25_index = BM25Okapi([tokenize(d["content"]) for d in docs])
    rag._embedding_model = _Model()
    rag.collection = _Collection(rag)
    scored = []
    real = rag.bm25_index.get_scores
    rag.bm25_index.get_scores = lambda q: scored.append(q) or real(q)
    out = rag.retrieve_within(["theft of property", " theft of property ", "injunction"], [BNS, CPC, "Other Act"], 2)
    assert rag._embedding_model.calls == ["theft of property", "injunction"]       # not once per Act
    assert len(scored) == 2
    assert [d["metadata"]["act"] for d in out] == [BNS, BNS, CPC, CPC]
    assert out[0]["id"] == docs[0]["id"]
