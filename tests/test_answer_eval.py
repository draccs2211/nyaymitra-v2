"""
Answer-level evaluation (backend/evaluation/answer_eval.py): golden set integrity and the scoring code,
with fake pipeline states and a fake judge. No paid APIs.
Run: pytest tests/test_answer_eval.py -v
"""
import re

import pytest

from backend.evaluation import answer_eval as ev
from backend.evaluation.retrieval_eval import is_relevant

ITEMS = ev.load_items()


# ─── golden set ───────────────────────────────────────────────────────────────

class TestGoldenSet:
    def test_ids_unique_and_fields(self):
        ids = [i["id"] for i in ITEMS]
        assert len(ids) == len(set(ids)) and len(ids) >= 20
        for i in ITEMS:
            assert i["language"] in ("en", "hi", "hinglish") and i["question"].strip()
            assert set(i) <= {"id", "language", "question", "jurisdiction", "expect_provisions", "expect_actions",
                              "expect_urgent", "forbidden", "note"}, i["id"]
            for pattern in i.get("forbidden", []):
                re.compile(pattern)

    def test_every_language_covered(self):
        assert {i["language"] for i in ITEMS} == {"en", "hi", "hinglish"}

    def test_hindi_questions_are_in_devanagari(self):
        for i in ITEMS:
            if i["language"] == "hi":
                assert ev.devanagari_share(i["question"]) > 0.9, i["id"]

    def test_expected_provisions_exist_in_the_corpus(self):
        """Every expected provision matches exactly one Act's section in data/legal_corpus (no invented ones)."""
        from backend.data_loader import build_documents
        metas = [d["metadata"] for d in build_documents()]
        for item in ITEMS:
            for p in item.get("expect_provisions", []):
                acts = {m["act"] for m in metas if is_relevant(m, [p])}
                assert len(acts) == 1, f"{item['id']}: {p} matches {sorted(acts)}"

    def test_marked_unreviewed_until_a_lawyer_checks(self):
        import json
        with open(ev.EVAL_SET, encoding="utf-8") as f:
            assert json.load(f)["reviewed"] is False


# ─── scoring ──────────────────────────────────────────────────────────────────

class TestNumberCited:
    @pytest.mark.parametrize("text,section,ok", [
        ("Under Section 138 of the NI Act ...", "138", True),
        ("धारा १३८ के तहत", "138", True),
        ("s.1380 is different", "138", False),
        ("Rs 1,38,000", "138", False),
        ("Order XXXIX Rule 1 CPC", "Order XXXIX Rule 1", True),
        ("Order 39 Rule 1", "Order XXXIX Rule 1", True),
        ("O. 39 r. 1", "Order XXXIX Rule 1", True),
        ("Order XXXIX Rule 2", "Order XXXIX Rule 1", False),
        ("Article 19 of the Schedule", "Article 19", True),
        ("Section 13B HMA", "13B", True),
        ("Section 13 HMA", "13B", False),
    ])
    def test_forms(self, text, section, ok):
        assert ev.number_cited(text, section) is ok


class TestLanguage:
    def test_hindi(self):
        assert ev.language_ok("hi", "मुवक्किल को धारा 482 BNSS के तहत आवेदन करना चाहिए।")
        assert not ev.language_ok("hi", "The client should apply under section 482 BNSS.")

    def test_english_and_hinglish_answers_are_english(self):
        assert ev.language_ok("en", "Apply under section 482 of the Bharatiya Nagarik Suraksha Sanhita.")
        assert ev.language_ok("hinglish", "The client may apply to the Sessions Court (सत्र न्यायालय) or the High Court under section 482 for a direction for bail; collect the complaint copy and any notice received.")
        assert not ev.language_ok("hinglish", "मुवक्किल सत्र न्यायालय में आवेदन करे।")


def _state(**kw):
    base = {
        "final_response": "Under Section 138 of the Negotiable Instruments Act a demand notice is needed.",
        "case_analysis": {"summary": "Cheque dishonoured.", "missing_facts": ["date of return memo"],
                          "questions_for_lawyer": ["Was a notice sent?"]},
        "analysis_unverified_citations": [], "draft_unverified_citations": [],
        "research_results": [], "requested_actions": ["research"], "is_emergency": False, "case_facts": {},
    }
    base.update(kw)
    return base


DOC = {"content": "138. Dishonour of cheque ... within thirty days ... fifteen days of the receipt of the said notice",
       "metadata": {"act": "The Negotiable Instruments Act, 1881", "section": "138"}}
ITEM = {"id": "x", "language": "en", "question": "Cheque bounced.",
        "expect_provisions": [{"act": "Negotiable Instruments", "section": "138"}]}


class TestCheckAnswer:
    def test_good_answer_passes(self):
        checks = ev.check_answer(ITEM, _state(research_results=[DOC]), [DOC])
        assert checks == {"grounded": True, "cited": True, "guard": True, "durations": True, "no_verdict": True,
                          "language": True, "structure": True, "urgency": None, "actions": None, "forbidden": True}

    def test_failures(self):
        item = {**ITEM, "expect_urgent": True, "expect_actions": ["drafting"], "forbidden": [r"30[- ]days?\b"]}
        state = _state(final_response="This is a strong case. Return is due in 30 days under the Act.",
                       analysis_unverified_citations=["Section 999"],
                       case_analysis={"summary": "x", "missing_facts": [], "questions_for_lawyer": []})
        checks = ev.check_answer(item, state, [])
        assert {c for c, v in checks.items() if v is False} == {
            "grounded", "cited", "guard", "durations", "no_verdict", "structure", "urgency", "actions", "forbidden"}

    def test_hindi_verdict_words(self):
        assert ev.VERDICT_RE.search("आपका मामला मज़बूत मामला है")
        assert ev.VERDICT_RE.search("जीतने की अच्छी संभावना है")
        assert not ev.VERDICT_RE.search("कौन से तथ्य अभी गायब हैं")

    def test_item_without_expected_provisions(self):
        item = {"id": "y", "language": "en", "question": "Contract damages?", "expect_provisions": [],
                "forbidden": [r"(?i)section\s*73\b"]}
        checks = ev.check_answer(item, _state(final_response="The texts do not cover the Contract Act."), [])
        assert checks["grounded"] is None and checks["cited"] is None and checks["forbidden"] is True


class TestJudgeAndReport:
    ANSWER = ("Send a notice within 30 days of the return memo. The fine may extend to twice the amount. "
              "File the complaint before the High Court. Interest at 9% is payable.")

    def test_summarize_judgement(self):
        out = ev.summarize_judgement({"claims": [
            {"claim": "Notice within 30 days of return", "answer_quote": "notice within 30 days of the return memo",
             "verdict": "supported", "source_quote": "within thirty days"},
            {"claim": "Fine up to twice the amount", "answer_quote": "fine may extend to twice the amount",
             "verdict": "supported"},
            {"claim": "Complaint before the High Court", "answer_quote": "File the complaint before the High Court",
             "verdict": "contradicted", "source_quote": "Magistrate"},
            {"claim": "Interest at 9%", "answer_quote": "Interest at 9% is payable", "verdict": "not_in_sources"},
            {"verdict": "supported"},                                  # no claim text: ignored
        ]}, self.ANSWER)
        assert out["faithfulness"] == 0.5 and out["contradicted"] == 1 and out["not_in_sources"] == 1
        assert [u["claim"] for u in out["unsupported"]] == ["Complaint before the High Court", "Interest at 9%"]
        assert out["dropped_unquoted"] == 0

    def test_claims_not_quoted_from_the_answer_are_dropped(self):
        """Seen in the 2026-12-06 run: the judge 'found' a seven-year forgery penalty the answer never stated."""
        out = ev.summarize_judgement({"claims": [
            {"claim": "Forgery: up to seven years", "answer_quote": "forgery shall be punished with seven years",
             "verdict": "contradicted"},
            {"claim": "Fine up to twice the amount", "verdict": "supported"},             # no quote
            {"claim": "Notice", "answer_quote": "Send a notice within 30 days", "verdict": "supported"},
        ]}, self.ANSWER)
        assert out["dropped_unquoted"] == 2 and out["supported"] == 1 and out["contradicted"] == 0
        assert out["faithfulness"] == 1.0

    def test_no_claims(self):
        assert ev.summarize_judgement({"claims": []}, "x")["faithfulness"] is None

    def test_sources_text_is_capped(self):
        docs = [{"content": "x" * 5000, "metadata": {"act": "A", "section": str(i)}} for i in range(10)]
        text = ev.sources_text(docs)
        assert len(text) <= ev.MAX_SOURCE_CHARS and text.startswith("[A s.0]")

    def test_evaluate_item_with_fake_pipeline_and_judge(self, monkeypatch):
        import backend.agents.analysis as analysis
        monkeypatch.setattr(analysis, "context_documents", lambda state: [DOC])
        run = lambda item: _state(research_results=[DOC], tokens_used=1200)          # noqa: E731
        fake_judge = lambda answer, docs: ({"faithfulness": 1.0, "unsupported": []}, 300)  # noqa: E731
        row = ev.evaluate_item(ITEM, run, judge_fn=fake_judge)
        assert row["tokens"] == 1500 and row["judge"]["faithfulness"] == 1.0
        assert row["sources"] == ["The Negotiable Instruments Act, 1881 138"]
        assert all(v is not False for v in row["checks"].values())

    def test_judge_sees_the_answer_without_the_urgent_alert(self, monkeypatch):
        import backend.agents.analysis as analysis
        from backend.agents.guardian import build_lawyer_alert
        monkeypatch.setattr(analysis, "context_documents", lambda state: [DOC])
        alert = build_lawyer_alert("anticipatory_bail_urgent", "HIGH", language="hi")
        answer = alert + "\n\nThe answer itself."
        run = lambda item: _state(research_results=[DOC], urgent_alert=alert, final_response=answer)  # noqa: E731
        judged = []
        row = ev.evaluate_item(ITEM, run, judge_fn=lambda a, d: judged.append(a) or ({"faithfulness": 1.0}, 0))
        assert judged == ["The answer itself."]
        assert row["answer"].startswith(alert)                       # the report keeps the full answer
        assert ev.judged_text({"final_response": "No alert."}) == "No alert."

    def test_pipeline_error_is_recorded_not_raised(self):
        def boom(item):
            raise TimeoutError("LLM timeout")
        row = ev.evaluate_item(ITEM, boom, use_judge=False)
        assert row["error"].startswith("TimeoutError") and row["checks"] == {}

    def test_aggregate_and_regressions(self):
        rows = [
            {"id": "a", "language": "en", "checks": {"grounded": True, "cited": True, "urgency": None},
             "judge": {"faithfulness": 1.0}, "tokens": 10},
            {"id": "b", "language": "hi", "checks": {"grounded": False, "cited": True}, "judge": None, "tokens": 5},
            {"id": "c", "language": "hi", "error": "boom", "checks": {}, "judge": None, "tokens": 0},
        ]
        agg = ev.aggregate(rows)
        assert agg["items"] == 3 and agg["errors"] == 1 and agg["all_checks_passed"] == 1 and agg["tokens"] == 15
        assert agg["overall"]["grounded"] == 0.5 and agg["overall"]["urgency"] is None
        assert agg["overall"]["faithfulness"] == 1.0 and agg["by_language"]["hi"]["grounded"] == 0.0
        baseline = {"rows": [
            {"id": "a", "checks": {"grounded": True}, "judge": {"faithfulness": 1.0}},
            {"id": "b", "checks": {"grounded": True}},
            {"id": "c", "checks": {}},
        ]}
        now = {"rows": [
            {"id": "a", "checks": {"grounded": True}, "judge": {"faithfulness": 0.5}},
            {"id": "b", "checks": {"grounded": False}},
            {"id": "c", "error": "boom", "checks": {}},
        ]}
        assert ev.regressions(now, baseline) == [
            "a: faithfulness 1.0 -> 0.5", "b: grounded passed before, fails now", "c: now fails to run (boom)"]


def test_a_fallback_answer_is_an_error_not_a_result():
    """The credit ran out in the middle of a run (2026-12-16): agents fell back and the report said "0 errors"."""
    from backend.evaluation.answer_eval import evaluate_item
    from backend.llm import chat_json

    class NoCredit:
        def __init__(self, **kw):
            raise RuntimeError("insufficient_quota")

    def run(item):
        try:
            chat_json(NoCredit, "s", "u", max_tokens=1)
        except RuntimeError:
            pass
        return {"final_response": "Automated analysis is unavailable"}
    row = evaluate_item({"id": "x", "language": "en", "question": "q"}, run, use_judge=False)
    assert "1 AI call(s) failed" in row["error"] and row["checks"] == {}


# ─── Cohere rerank (2026-12-17: the trial limit ran out at question 20, the run went on in RRF order) ────────

class TestRerankWatch:
    ITEMS2 = [{"id": "a", "language": "en", "question": "q1"}, {"id": "b", "language": "en", "question": "q2"},
              {"id": "c", "language": "en", "question": "q3"}]

    def setup(self, monkeypatch, tmp_path, problem=None, stop_after=None):
        import backend.agents.analysis as analysis
        monkeypatch.setattr(analysis, "context_documents", lambda state: [])
        monkeypatch.setattr(ev, "load_items", lambda: self.ITEMS2)
        counter = {"n": 0, "asked": []}

        def run(item):
            counter["asked"].append(item["id"])
            if stop_after and item["id"] == stop_after:
                counter["n"] += 1               # this item's search fell back to RRF order
            return {"final_response": "**Answer**\nx"}
        monkeypatch.setattr(ev, "make_runner", lambda: run)
        monkeypatch.setattr(ev, "rerank_fallbacks", lambda: counter["n"])
        monkeypatch.setattr(ev, "rerank_problem", lambda: problem)
        return counter, str(tmp_path / "r.json")

    def test_not_started_when_cohere_does_not_rank(self, monkeypatch, tmp_path, capsys):
        counter, out = self.setup(monkeypatch, tmp_path, problem="Cohere rerank failed (HTTP 429)")
        assert ev.main(["--no-judge", "--out", out]) == 2
        assert counter["asked"] == [] and "HTTP 429" in capsys.readouterr().out

    def test_stops_when_cohere_stops(self, monkeypatch, tmp_path):
        import json
        counter, out = self.setup(monkeypatch, tmp_path, stop_after="b")
        assert ev.main(["--no-judge", "--out", out]) == 2
        assert counter["asked"] == ["a", "b"]                    # c was not run
        with open(out, encoding="utf-8") as f:
            report = json.load(f)
        assert [r["reranked"] for r in report["rows"]] == [True, False]
        assert report["stopped"].startswith("Cohere stopped ranking at b (item 2 of 3)")

    def test_allow_unranked_goes_on(self, monkeypatch, tmp_path):
        counter, out = self.setup(monkeypatch, tmp_path, problem="no Cohere key is configured", stop_after="b")
        assert ev.main(["--no-judge", "--out", out, "--allow-unranked"]) == 0
        assert counter["asked"] == ["a", "b", "c"]

    def test_without_a_key_reranked_is_unknown(self):
        row = ev.evaluate_item({"id": "x", "language": "en", "question": "q"},
                               lambda item: {"final_response": "x"}, use_judge=False)
        assert row["reranked"] is None

    def test_the_check_call(self, monkeypatch):
        from backend.rag import hybrid_search
        rag = hybrid_search.hybrid_rag
        monkeypatch.setattr(rag, "cohere_client", None)
        assert ev.rerank_problem() == "no Cohere key is configured" and ev.rerank_fallbacks() is None

        class Limited:
            def rerank(self, **kw):
                err = RuntimeError("trial limit")
                err.status_code = 429
                raise err
        monkeypatch.setattr(rag, "cohere_client", Limited())
        monkeypatch.setattr(rag, "_rerank_disabled_until", 0.0)
        assert ev.rerank_problem() == "Cohere rerank failed (HTTP 429)"
