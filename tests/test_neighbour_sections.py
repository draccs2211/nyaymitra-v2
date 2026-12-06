"""
Neighbouring sections in the rerank pool (golden set 2026-12-07: top 3 for 22/25 items vs 20/25).
No paid APIs, no Chroma: a HybridRAG with an in-memory BM25 copy only.
Run: pytest tests/test_neighbour_sections.py -v
"""
from backend.rag.hybrid_search import HybridRAG, section_key

BNSS = "The Bharatiya Nagarik Suraksha Sanhita, 2023"
CPC = "The Code of Civil Procedure, 1908"
LIM = "The Limitation Act, 1963"


def _doc(act, section, part="", doc_type="statute_section", jurisdiction="IN"):
    cid = f"{act[:4]}:{section}:{part or 1}"
    head = f"{act} — Section {section}: title" + (f" (part {part})" if part else "")
    return {"id": cid, "content": head + "\ntext of " + section,
            "metadata": {"act": act, "section": section, "doc_type": doc_type, "jurisdiction": jurisdiction}}


def _rag(docs):
    rag = HybridRAG.__new__(HybridRAG)
    rag.bm25_ids = [d["id"] for d in docs]
    rag.bm25_docs = [d["content"] for d in docs]
    rag.bm25_metas = [d["metadata"] for d in docs]
    rag._neighbours = None
    return rag


CORPUS = [
    _doc(BNSS, "49"), _doc(BNSS, "47"), _doc(BNSS, "48", "2/2"), _doc(BNSS, "48", "1/2"), _doc(BNSS, "48A"),
    _doc(BNSS, "46"),
    _doc(CPC, "Order XXXIX Rule 2"), _doc(CPC, "Order IX Rule 1"), _doc(CPC, "Order XXXIX Rule 1"),
    _doc(CPC, "Order XXXIX Rule 2A"), _doc(CPC, "151"),
    _doc(LIM, "32"), _doc(LIM, "Article 1"), _doc(LIM, "Article 2"), _doc(LIM, "Second Schedule"),
    {"id": "summary:1", "content": "A summary", "metadata": {"act": BNSS, "doc_type": "act"}},
]


def _sections(docs):
    return [(d["metadata"]["act"][:4], d["metadata"]["section"]) for d in docs]


def test_section_key_orders_like_the_act():
    labels = ["49", "48A", "48", "100", "47"]
    assert sorted(labels, key=lambda s: section_key(s)[1]) == ["47", "48", "48A", "49", "100"]
    orders = ["Order XXXIX Rule 2A", "Order IX Rule 1", "Order XXXIX Rule 1", "Order XL Rule 1", "Order XXXIX Rule 2"]
    assert sorted(orders, key=lambda s: section_key(s)[1]) == [
        "Order IX Rule 1", "Order XXXIX Rule 1", "Order XXXIX Rule 2", "Order XXXIX Rule 2A", "Order XL Rule 1"]
    assert section_key("Article 12")[0] == "article" and section_key("12")[0] == "section"
    assert section_key("Second Schedule") == (None, None) and section_key("") == (None, None)


def test_neighbours_on_each_side_in_act_order():
    rag = _rag(CORPUS)
    hit = [_doc(BNSS, "48", "1/2")]
    out = rag.neighbour_sections(hit, width=1)
    assert _sections(out) == [("The ", "47"), ("The ", "48A")]
    assert all(d["source"] == "neighbour" for d in out)
    assert _sections(rag.neighbour_sections(hit, width=2)) == [("The ", s) for s in ("46", "47", "48A", "49")]


def test_first_part_of_a_neighbour_is_used():
    rag = _rag(CORPUS)
    out = rag.neighbour_sections([_doc(BNSS, "47")], width=1)
    assert [d["id"] for d in out] == [f"{BNSS[:4]}:46:1", f"{BNSS[:4]}:48:1/2"]


def test_hits_already_in_the_pool_are_not_repeated():
    rag = _rag(CORPUS)
    pool = [_doc(BNSS, "48", "1/2"), _doc(BNSS, "47")]
    out = rag.neighbour_sections(pool, width=1)
    assert _sections(out) == [("The ", "48A"), ("The ", "46")]


def test_cpc_orders_articles_and_schedules():
    rag = _rag(CORPUS)
    out = rag.neighbour_sections([_doc(CPC, "Order XXXIX Rule 1")], width=1)
    assert [d["metadata"]["section"] for d in out] == ["Order IX Rule 1", "Order XXXIX Rule 2"]
    # sections and Schedule Articles are separate sequences; schedules and summaries have no neighbours
    assert [d["metadata"]["section"] for d in rag.neighbour_sections([_doc(LIM, "32")], width=1)] == []
    assert [d["metadata"]["section"] for d in rag.neighbour_sections([_doc(LIM, "Article 1")], width=1)] == ["Article 2"]
    assert rag.neighbour_sections([_doc(LIM, "Second Schedule")], width=1) == []
    assert rag.neighbour_sections([CORPUS[-1]], width=1) == []


def test_width_zero_turns_it_off():
    assert _rag(CORPUS).neighbour_sections([_doc(BNSS, "48", "1/2")], width=0) == []


def test_index_rebuilt_after_corpus_change():
    rag = _rag(CORPUS)
    rag.neighbour_sections([_doc(BNSS, "48", "1/2")], width=1)
    rag.build_bm25_index = HybridRAG.build_bm25_index.__get__(rag)
    rag._save_bm25_index = lambda: None
    rag.build_bm25_index([_doc(BNSS, "48"), _doc(BNSS, "50")])
    assert _sections(rag.neighbour_sections([_doc(BNSS, "48")], width=1)) == [("The ", "50")]


def test_search_reranks_hits_plus_neighbours_and_keeps_rrf_top(monkeypatch):
    rag = _rag(CORPUS + [_doc("UP Act", "5", jurisdiction="IN-UP"), _doc("UP Act", "6", jurisdiction="IN-UP")])
    fused = [_doc(BNSS, "48", "1/2"), _doc("UP Act", "5", jurisdiction="IN-UP")]
    monkeypatch.setattr(rag, "retrieve", lambda queries, top_k: [dict(d) for d in fused], raising=False)
    seen = []

    def rerank(q, docs, top_k):
        seen.append(_sections(docs))
        return docs[:top_k]
    monkeypatch.setattr(rag, "rerank", rerank, raising=False)
    out = rag.search("q", jurisdiction="IN-UP")
    assert seen[0] == [("The ", "48"), ("UP A", "5"), ("The ", "47"), ("The ", "48A"), ("UP A", "6")]
    assert _sections(out[:2]) == [("The ", "48"), ("UP A", "5")]      # without Cohere: RRF top unchanged

    seen.clear()                                                        # another state: its law never added
    fused = [_doc(BNSS, "48", "1/2"), _doc("UP Act", "5", jurisdiction="IN-UP")]
    monkeypatch.setattr(rag, "retrieve", lambda queries, top_k: [fused[0]], raising=False)
    monkeypatch.setattr(rag, "neighbour_sections", lambda docs: [_doc("UP Act", "6", jurisdiction="IN-UP")],
                        raising=False)
    rag.search("q", jurisdiction="IN-MH")
    assert seen[0] == [("The ", "48")]


IRC = "The Industrial Relations Code, 2020"
IRC_CORPUS = [_doc(IRC, str(n)) for n in range(60, 90)] + [_doc(BNSS, "47"), _doc(BNSS, "60")]


def test_sections_between_close_hits_of_one_act():
    rag = _rag(IRC_CORPUS)
    hits = [_doc(IRC, "67"), _doc(BNSS, "47"), _doc(IRC, "75")]     # IRC 70 lies between (2026-12-07)
    out = [d["metadata"]["section"] for d in rag.neighbour_sections(hits, width=0, span=8)]
    assert out == ["68", "69", "70", "71", "72", "73", "74"]
    assert rag.neighbour_sections(hits, width=0, span=7) == []                         # 8 apart > span
    # only the first span_top hits count; other Acts never fill gaps of this one
    assert rag.neighbour_sections([_doc(IRC, "67"), _doc(BNSS, "47"), _doc(IRC, "75")],
                                  width=0, span=8, span_top=2) == []
    assert rag.neighbour_sections([_doc(BNSS, "47"), _doc(IRC, "62")], width=0, span=20) == []


def test_width_and_span_together_have_no_duplicates():
    rag = _rag(IRC_CORPUS)
    out = [d["metadata"]["section"] for d in rag.neighbour_sections([_doc(IRC, "67"), _doc(IRC, "70")],
                                                                    width=1, span=8)]
    assert out == ["66", "68", "69", "71"]


def _search_with(rag, monkeypatch, reranked_scores):
    docs = [_doc(BNSS, "48", "1/2"), _doc(CPC, "Order XXXIX Rule 1")]
    docs[0]["metadata"]["domain"] = "criminal"
    docs[1]["metadata"]["domain"] = "civil"
    monkeypatch.setattr(rag, "retrieve", lambda queries, top_k: [dict(d) for d in docs], raising=False)
    monkeypatch.setattr(rag, "neighbour_sections", lambda d: [], raising=False)

    def rerank(q, pool, top_k):
        if not reranked_scores:
            return pool[:top_k]                                          # Cohere down: RRF order
        return [{**pool[1], "rerank_score": 0.9}, {**pool[0], "rerank_score": 0.2}]
    monkeypatch.setattr(rag, "rerank", rerank, raising=False)
    return [d["metadata"]["section"] for d in rag.search("q", legal_domain="property")]


def test_domain_label_does_not_drop_reranked_hits(monkeypatch):
    # a "property" question whose best provision is tagged "civil" (CPC injunction, golden set 2026-12-07)
    assert _search_with(_rag(CORPUS), monkeypatch, True) == ["Order XXXIX Rule 1", "48"]


def test_domain_label_still_filters_the_rrf_fallback(monkeypatch):
    rag = _rag(CORPUS)
    docs = [_doc(BNSS, "48", "1/2"), {**_doc(LIM, "32"), "metadata": {**_doc(LIM, "32")["metadata"], "domain": "property"}}]
    docs[0]["metadata"]["domain"] = "criminal"
    monkeypatch.setattr(rag, "retrieve", lambda queries, top_k: [dict(d) for d in docs], raising=False)
    monkeypatch.setattr(rag, "neighbour_sections", lambda d: [], raising=False)
    monkeypatch.setattr(rag, "rerank", lambda q, pool, top_k: pool[:top_k], raising=False)
    assert [d["metadata"]["section"] for d in rag.search("q", legal_domain="property")] == ["32"]
    # nothing in the domain: unfiltered, as before
    assert _search_with(_rag(CORPUS), monkeypatch, False) == ["48", "Order XXXIX Rule 1"]
