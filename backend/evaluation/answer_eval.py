"""
Answer-level evaluation of the whole pipeline on a golden question set. PAID: every item runs the
real pipeline (gpt-4o-mini, ~4-6 calls) plus one judge call; run on purpose, e.g. after prompt changes.

    python -m backend.evaluation.answer_eval                         # all items -> answer_eval_report.json
    python -m backend.evaluation.answer_eval --ids ni138-en bns318-en
    python -m backend.evaluation.answer_eval --no-judge              # code checks only (pipeline still paid)
    python -m backend.evaluation.answer_eval --baseline old.json     # exit 1 if a check got worse

Code checks per answer (None = not applicable to the item):
  grounded     every expected provision is among the documents the answer was given
  cited        the answer names at least one expected provision number
  guard        the citation guard flagged nothing (provisions/Acts not in the sources)
  durations    no time limit in the answer that is not in the sources, question or facts
  no_verdict   no "strong/weak case" / "likely to win" wording (EN/HI)
  language     Hindi questions answered in Devanagari; English and Hinglish in English
  structure    missing facts are present (None for a general question of law)
  urgency      guardian's urgency matches the item (only items with expect_urgent)
  actions      the requested actions include the item's (e.g. drafting)
  forbidden    none of the item's forbidden patterns appear (known-wrong claims)
Judge (one LLM call): each statement of law in the answer is checked against the source texts:
faithfulness = supported / (supported + not_in_sources + contradicted). The unsupported ones are listed
for a lawyer to look at; the judge is a model too, so read them, don't just trust the number.

The golden set (answer_eval_set.json) is a DRAFT until a lawyer reviews it ("reviewed": false).
"""
import argparse
import json
import os
import re
import time
import uuid
from typing import Callable, Dict, List, Optional, Tuple

from backend.evaluation.retrieval_eval import is_relevant

EVAL_SET = os.path.join(os.path.dirname(__file__), "answer_eval_set.json")
DEFAULT_REPORT = "answer_eval_report.json"
CHECKS = ("grounded", "cited", "guard", "durations", "no_verdict", "language", "structure",
          "urgency", "actions", "forbidden")
MAX_SOURCE_CHARS = 14000          # source text given to the judge
MAX_ANSWER_CHARS = 8000

_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
VERDICT_RE = re.compile(
    r"\b(strong|weak)\s+case\b|\bcase is (strong|weak)\b|\blikely to (win|lose|succeed|fail)\b"
    r"|\bgood chances? of (winning|success)\b|मज़?बूत\s+(मामला|केस)|कमज़?ोर\s+(मामला|केस)|जीतने\s+की\s+(अच्छी\s+)?संभावना",
    re.IGNORECASE)
_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def load_items(path: str = EVAL_SET) -> List[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["items"]


# ─── code checks (pure functions) ─────────────────────────────────────────────

def _roman_to_int(s: str) -> int:
    total, prev = 0, 0
    for ch in reversed(s.upper()):
        v = _ROMAN.get(ch, 0)
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


def section_patterns(section: str) -> List[re.Pattern]:
    """Ways an answer may name a stored section: '138', '13B', 'Order XXXIX Rule 1' (or 39), 'Article 19'."""
    m = re.match(r"(?i)order\s+([IVXLC]+)\s+rule\s+(\d+)", section)
    if m:
        roman, rule = m.group(1).upper(), m.group(2)
        return [re.compile(rf"(?i)(order|आदेश|O\.)\s*({roman}|{_roman_to_int(roman)})\b[^\n]{{0,15}}?(?<!\d){rule}\b")]
    m = re.match(r"(?i)(?:section|article)\s+(\w+)", section)
    num = m.group(1) if m else section
    return [re.compile(rf"(?i)(?<![\w/]){re.escape(num)}(?![\w])")]


def number_cited(text: str, section: str) -> bool:
    text = (text or "").translate(_DEV_DIGITS)
    return any(p.search(text) for p in section_patterns(section))


def devanagari_share(text: str) -> float:
    dev = len(re.findall(r"[ऀ-ॿ]", text or ""))
    lat = len(re.findall(r"[A-Za-z]", text or ""))
    return dev / (dev + lat) if dev + lat else 0.0


def language_ok(language: str, text: str) -> bool:
    share = devanagari_share(text)
    return share >= 0.6 if language == "hi" else share <= 0.15


def _metas(docs: List[dict]) -> List[dict]:
    return [d.get("metadata") or {} for d in docs]


def check_answer(item: dict, state: dict, context_docs: List[dict]) -> Dict[str, Optional[bool]]:
    """All code checks for one item; state = the pipeline's final state."""
    from backend.utils.citations import find_unverified_durations, research_context
    answer = state.get("final_response") or ""
    expected = item.get("expect_provisions") or []
    metas = _metas(context_docs)
    ca = state.get("case_analysis") or {}
    facts_text = json.dumps(state.get("case_facts") or {}, ensure_ascii=False)
    allowed = research_context(state) + "\n" + item["question"] + "\n" + facts_text
    checks: Dict[str, Optional[bool]] = {
        "grounded": all(any(is_relevant(m, [p]) for m in metas) for p in expected) if expected else None,
        "cited": any(number_cited(answer, p["section"]) for p in expected) if expected else None,
        "guard": not (state.get("analysis_unverified_citations") or state.get("draft_unverified_citations")),
        "durations": not find_unverified_durations([answer], allowed),
        "no_verdict": not VERDICT_RE.search(answer),
        "language": language_ok(item["language"], ca.get("answer") or ca.get("summary") or answer),
        # a general question of law has no facts to ask for
        "structure": bool(ca.get("missing_facts")) if ca.get("question_type") != "law" else None,
        "urgency": (bool(state.get("is_emergency")) == item["expect_urgent"]) if "expect_urgent" in item else None,
        "actions": set(item["expect_actions"]) <= set(state.get("requested_actions") or [])
        if item.get("expect_actions") else None,
        "forbidden": not any(re.search(p, answer) for p in item.get("forbidden") or []),
    }
    return checks


# ─── judge ────────────────────────────────────────────────────────────────────

JUDGE_PROMPT = """You check a legal research answer against the SOURCES it was given (Indian statute texts).

List every statement in the ANSWER that says what the law is: what a provision says or requires, a time
limit, a penalty, which court or authority deals with it, a procedure the law lays down, or that a law
is repealed or replaced. Skip advice to the lawyer, facts of the client's matter, missing facts,
questions, disclaimers and general suggestions ("collect evidence").

For each statement give a verdict:
- "supported": the SOURCES say this (wording may differ; a correct summary counts),
- "not_in_sources": the SOURCES do not say this (it may be true law, but it is not in them),
- "contradicted": the SOURCES say something different.
Copy the exact words of the ANSWER that make the statement into answer_quote (no paraphrase), and
quote the source sentence that supports or contradicts it (empty for not_in_sources).
Only list statements the ANSWER really makes. The ANSWER may be in Hindi; write each claim in English
(answer_quote stays in the ANSWER's own words).

Return JSON: {"claims": [{"claim": "...", "answer_quote": "...", "verdict": "supported|not_in_sources|contradicted", "source_quote": "..."}]}"""


def sources_text(docs: List[dict]) -> str:
    parts, used = [], 0
    for d in docs:
        m = d.get("metadata") or {}
        head = " ".join(x for x in (m.get("act", ""), f"s.{m['section']}" if m.get("section") else "") if x)
        block = f"[{head}] {d.get('content', '')}"
        if used + len(block) > MAX_SOURCE_CHARS:
            break
        parts.append(block)
        used += len(block)
    return "\n\n".join(parts)


def summarize_judgement(data: dict, answer: str) -> dict:
    """Counts per verdict. A claim counts only if its answer_quote is really in the answer (the judge
    is a model too: claims it attributes to the answer without quoting it are dropped)."""
    from backend.agents.contradictions import quote_key
    answer_key = quote_key(answer)
    raw = [c for c in (data.get("claims") or []) if isinstance(c, dict) and c.get("claim")]
    claims = [c for c in raw if len(quote_key(c.get("answer_quote") or "")) >= 4
              and quote_key(c["answer_quote"]) in answer_key]
    counts = {v: sum(c.get("verdict") == v for c in claims) for v in ("supported", "not_in_sources", "contradicted")}
    total = sum(counts.values())
    return {
        "faithfulness": round(counts["supported"] / total, 3) if total else None,
        **counts,
        "dropped_unquoted": len(raw) - len(claims),
        "unsupported": [{"claim": c["claim"], "verdict": c.get("verdict"), "source_quote": c.get("source_quote", "")}
                        for c in claims if c.get("verdict") in ("not_in_sources", "contradicted")],
    }


def judge(answer: str, docs: List[dict]) -> Tuple[dict, int]:
    from openai import OpenAI
    from backend.llm import chat_json
    user = f"SOURCES:\n{sources_text(docs) or '(none)'}\n\nANSWER:\n{answer[:MAX_ANSWER_CHARS]}"
    data, usage = chat_json(OpenAI, JUDGE_PROMPT, user, max_tokens=2500, temperature=0.0)
    return summarize_judgement(data, answer[:MAX_ANSWER_CHARS]), usage.total


def judged_text(state: dict) -> str:
    """The answer the judge checks: the final response without the guardian's urgent alert. The alert is
    a fixed template checked against the corpus by tests/test_guardian_alert.py, not text written from
    the retrieved sources, so judging it against them only measured the template (2026-12-07: most
    "not in sources" claims of the urgent Hindi items came from the alert)."""
    answer = state.get("final_response") or ""
    alert = state.get("urgent_alert") or ""
    if alert and answer.startswith(alert):
        answer = answer[len(alert):].lstrip()
    return answer[:MAX_ANSWER_CHARS]


# ─── runner ───────────────────────────────────────────────────────────────────

def make_runner() -> Callable[[dict], dict]:
    """Runs one item through a fresh in-memory pipeline graph; returns the final state."""
    from langgraph.checkpoint.memory import InMemorySaver
    from backend.pipeline import build_graph
    from backend.state import initial_state
    graph = build_graph(checkpointer=InMemorySaver())

    def run(item: dict) -> dict:
        config = {"configurable": {"thread_id": f"eval-{uuid.uuid4()}"}}
        state = initial_state(user_query=item["question"], session_id=f"eval-{item['id']}", user_id="eval",
                              jurisdiction=item.get("jurisdiction", "IN"))
        graph.invoke(state, config)        # stops before human approval when a review is needed
        return dict(graph.get_state(config).values)
    return run


# ─── Cohere rerank ────────────────────────────────────────────────────────────
# The baseline was made with Cohere ranking the search results. On 2026-12-17 the trial key's monthly limit ran
# out at question 20: search fell back to RRF order without a word and half of a 379k-token run could not be
# compared. The run now checks Cohere before it starts and after every question.

def rerank_fallbacks() -> Optional[int]:
    """Searches this process answered in RRF order although Cohere is configured; None without a Cohere key."""
    from backend.rag.hybrid_search import hybrid_rag
    return hybrid_rag.rerank_fallbacks if hybrid_rag.cohere_client else None


def rerank_problem() -> Optional[str]:
    """None when Cohere ranks; else why not. One small call with two made-up texts (no client data)."""
    from backend.rag.hybrid_search import hybrid_rag
    if not hybrid_rag.cohere_client:
        return "no Cohere key is configured"
    before = hybrid_rag.rerank_fallbacks
    hybrid_rag.rerank("punishment for theft", [{"content": "Whoever commits theft shall be punished."},
                                               {"content": "The rent is payable every month."}], top_k=2)
    if hybrid_rag.rerank_fallbacks > before:
        return f"Cohere rerank failed (HTTP {hybrid_rag.rerank_status().get('last_error_status')})"
    return None


def evaluate_item(item: dict, run: Callable[[dict], dict], use_judge: bool = True,
                  judge_fn: Callable = judge, fallbacks: Callable[[], Optional[int]] = lambda: None) -> dict:
    from backend.agents.analysis import context_documents
    from backend.llm import failed_calls
    start = time.monotonic()
    failed_before = failed_calls()
    unranked_before = fallbacks()
    try:
        state = run(item)
        # agents fall back quietly when a call fails; on 2026-12-16 the OpenAI credit ran out after question 18
        # and the report still said "0 errors"
        if failed_calls() > failed_before:
            raise RuntimeError(f"{failed_calls() - failed_before} AI call(s) failed, the answer is a fallback (see the log)")
    except Exception as e:                                   # one failing item must not stop the run
        return {"id": item["id"], "language": item["language"], "error": f"{type(e).__name__}: {e}"[:300],
                "checks": {}, "judge": None, "tokens": 0, "seconds": round(time.monotonic() - start, 1)}
    docs = context_documents(state)
    row = {
        "id": item["id"], "language": item["language"],
        "checks": check_answer(item, state, docs),
        "sources": [f"{(d.get('metadata') or {}).get('act', '')} {(d.get('metadata') or {}).get('section', '')}".strip()
                    for d in docs],
        "unverified": (state.get("analysis_unverified_citations") or []) + (state.get("draft_unverified_citations") or []),
        "is_emergency": bool(state.get("is_emergency")),
        "requested_actions": state.get("requested_actions") or [],
        "tokens": int(state.get("tokens_used") or 0),
        # False: Cohere did not rank this item's search (RRF order), so it is not comparable with the baseline
        "reranked": None if unranked_before is None else fallbacks() == unranked_before,
        "judge": None,
        "answer": (state.get("final_response") or "")[:MAX_ANSWER_CHARS],
    }
    judged = judged_text(state)
    if use_judge and judged:
        try:
            row["judge"], judge_tokens = judge_fn(judged, docs)
            row["tokens"] += judge_tokens
        except Exception as e:
            row["judge"] = {"error": f"{type(e).__name__}: {e}"[:200]}
    row["seconds"] = round(time.monotonic() - start, 1)
    return row


def aggregate(rows: List[dict]) -> dict:
    """Pass rate per check (over items where it applies), overall and per language; mean faithfulness."""
    def rates(rs: List[dict]) -> Dict[str, Optional[float]]:
        out = {}
        for c in CHECKS:
            vals = [r["checks"].get(c) for r in rs if r["checks"].get(c) is not None]
            out[c] = round(sum(vals) / len(vals), 3) if vals else None
        faith = [r["judge"]["faithfulness"] for r in rs
                 if isinstance(r.get("judge"), dict) and r["judge"].get("faithfulness") is not None]
        out["faithfulness"] = round(sum(faith) / len(faith), 3) if faith else None
        return out
    langs = sorted({r["language"] for r in rows})
    ok_rows = [r for r in rows if not r.get("error")]
    return {
        "items": len(rows), "errors": sum(bool(r.get("error")) for r in rows),
        "all_checks_passed": sum(all(v is not False for v in r["checks"].values()) for r in ok_rows),
        "overall": rates(ok_rows),
        "by_language": {lang: rates([r for r in ok_rows if r["language"] == lang]) for lang in langs},
        "tokens": sum(r.get("tokens", 0) for r in rows),
    }


def regressions(report: dict, baseline: dict) -> List[str]:
    """Items whose check passed in the baseline and fails now, and items that now error."""
    old = {r["id"]: r for r in baseline.get("rows", [])}
    out = []
    for r in report.get("rows", []):
        b = old.get(r["id"])
        if not b:
            continue
        if r.get("error") and not b.get("error"):
            out.append(f"{r['id']}: now fails to run ({r['error']})")
        for c in CHECKS:
            if b.get("checks", {}).get(c) is True and r.get("checks", {}).get(c) is False:
                out.append(f"{r['id']}: {c} passed before, fails now")
        fb = (b.get("judge") or {}).get("faithfulness")
        fr = (r.get("judge") or {}).get("faithfulness")
        if fb is not None and fr is not None and fr < fb - 0.25:
            out.append(f"{r['id']}: faithfulness {fb} -> {fr}")
    return out


def print_summary(report: dict) -> None:
    agg = report["summary"]
    print(f"\n{agg['items']} items, {agg['errors']} errors, all code checks passed: {agg['all_checks_passed']}, "
          f"tokens {agg['tokens']}")
    cols = list(CHECKS) + ["faithfulness"]
    print("\n" + "lang".ljust(10) + " ".join(c[:10].rjust(10) for c in cols))
    for name, rates in [("all", agg["overall"])] + list(agg["by_language"].items()):
        print(name.ljust(10) + " ".join(("-" if rates[c] is None else f"{rates[c]:.2f}").rjust(10) for c in cols))
    print("\nFailures:")
    for r in report["rows"]:
        bad = [c for c, v in r["checks"].items() if v is False]
        if r.get("error") or bad:
            print(f"  {r['id']}: {r.get('error') or ', '.join(bad)}")
    print("\nStatements of law not found in the sources (judge; for a lawyer to check):")
    for r in report["rows"]:
        for u in (r.get("judge") or {}).get("unsupported", [])[:5]:
            print(f"  {r['id']} [{u['verdict']}]: {u['claim'][:160]}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ids", nargs="*", help="only these item ids")
    p.add_argument("--no-judge", action="store_true", help="skip the faithfulness judge call")
    p.add_argument("--out", default=DEFAULT_REPORT)
    p.add_argument("--baseline", help="earlier report: exit 1 on regressions")
    p.add_argument("--allow-unranked", action="store_true",
                   help="run (and go on) although Cohere does not rank the search results; such a run cannot be "
                        "compared with a baseline made with Cohere")
    args = p.parse_args(argv)

    items = load_items()
    if args.ids:
        items = [i for i in items if i["id"] in set(args.ids)]
    if not args.allow_unranked:
        problem = rerank_problem()
        if problem:          # before any OpenAI call: a run without ranking is not comparable
            print(f"Not started: {problem}. The baseline was made with Cohere ranking the results; wait until it "
                  "works again or pass --allow-unranked.")
            return 2
    run = make_runner()
    rows = []
    stopped = None
    for n, item in enumerate(items, 1):
        print(f"[{n}/{len(items)}] {item['id']} ...", flush=True)
        row = evaluate_item(item, run, use_judge=not args.no_judge, fallbacks=rerank_fallbacks)
        rows.append(row)
        if row.get("reranked") is False and not args.allow_unranked:
            stopped = (f"Cohere stopped ranking at {item['id']} (item {n} of {len(items)}); "
                       f"the items after it were not run")
            print("Stopped: " + stopped, flush=True)
            break
    report = {"created": time.strftime("%Y-%m-%dT%H:%M:%S"), "set_reviewed": False, "rows": rows,
              "summary": aggregate(rows)}
    if stopped:
        report["stopped"] = stopped
    with open(EVAL_SET, encoding="utf-8") as f:
        report["set_reviewed"] = bool(json.load(f).get("reviewed"))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print_summary(report)
    print(f"\nReport: {args.out}" + ("" if report["set_reviewed"] else " (golden set not yet reviewed by a lawyer)"))
    unranked = [r["id"] for r in rows if r.get("reranked") is False]
    if unranked:
        print("Not ranked by Cohere (not comparable with a baseline made with it): " + ", ".join(unranked))
    if stopped:
        print("Stopped early: " + stopped)
        return 2
    if args.baseline:
        with open(args.baseline, encoding="utf-8") as f:
            regs = regressions(report, json.load(f))
        print("\nRegressions vs baseline:" + ("" if regs else " none"))
        for line in regs:
            print("  " + line)
        return 1 if regs else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
