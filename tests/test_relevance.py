"""
Free tests for the relevance check after search, the answer-first form and the sums in an answer (2026-12-16).
"""
from datetime import date

import pytest

from backend.agents import analysis, relevance, research
from backend.agents.schemas import AnalysisLLMOutput
from backend.agents.verification import build_sources_list, calculate_confidence, verification_agent
from backend.llm import Usage
from backend.state import initial_state
from backend.utils.arithmetic import find_wrong_sums
from backend.utils.dates import dates_in


def sec(act, section, text="text", score=0.5, part=""):
    return {"id": f"{act}-{section}{part}", "content": text, "rerank_score": score,
            "metadata": {"act": act, "section": section, "doc_type": "statute_section"}}


def note(topic, score=0.5):
    return {"id": topic, "content": "note", "rerank_score": score, "metadata": {"topic": topic, "doc_type": "guidance"}}


HSA, BNS, RTI = "The Hindu Succession Act, 1956", "The Bharatiya Nyaya Sanhita, 2023", "The Right to Information Act, 2005"


@pytest.fixture
def llm(monkeypatch):
    """Replies for the relevance / analysis calls, in order; records the prompts."""
    def install(module, *replies):
        prompts, queue = [], list(replies)

        def fake(client, system, user, **kw):
            prompts.append(user)
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply, Usage(100, 20)
        monkeypatch.setattr(module, "chat_json", fake)
        return prompts
    return install


class TestChoice:
    def test_deciding_provisions_first_then_helping_then_notes(self, llm):
        prompts = llm(relevance, {"decides": [3], "helps": [1], "notes": ["A"]})
        docs = [sec(HSA, "6"), sec(BNS, "303"), note("legal aid"), sec(HSA, "10")]
        got = relevance.choose("share?", "", docs)
        assert [d["id"] for d in got.kept] == [f"{HSA}-10", f"{HSA}-6", "legal aid"]
        assert got.tokens == 120
        # notes are listed apart, with letters, so they cannot take a section's place
        assert "BACKGROUND NOTES:\nA. " in prompts[0]

    def test_all_chunks_of_a_chosen_section_are_kept(self, llm):
        llm(relevance, {"decides": [1], "helps": []})
        got = relevance.choose("q", "", [sec(HSA, "6", part="a"), sec(BNS, "1"), sec(HSA, "6", part="b")])
        assert [d["id"] for d in got.kept] == [f"{HSA}-6a", f"{HSA}-6b"]

    def test_numbers_outside_the_list_bring_nothing_in(self, llm):
        llm(relevance, {"decides": [9, "x", 0, -1, None], "helps": ["2", 2]})
        got = relevance.choose("q", "", [sec(HSA, "6"), sec(BNS, "1")])
        assert [d["id"] for d in got.kept] == [f"{BNS}-1"]

    def test_nothing_chosen_is_a_result(self, llm):
        llm(relevance, {"decides": [], "helps": [], "notes": []})
        assert relevance.choose("GST?", "", [sec(HSA, "6")]).kept == []

    def test_reply_without_a_choice_raises(self, llm):
        llm(relevance, {"subject": "x"})
        with pytest.raises(ValueError):
            relevance.choose("q", "", [sec(HSA, "6")])

    def test_failed_call_falls_back_to_the_search_order(self, llm):
        llm(relevance, RuntimeError("down"))
        pool = [sec(HSA, str(i)) for i in range(12)]
        choice, checked = research.keep_relevant("q", "", "", pool)
        assert not checked and choice.kept == pool[:research.RERANK_TOP_K]


class TestLawMatch:
    def test_none_when_nothing_was_kept(self):
        assert relevance.law_match([], [], [sec(HSA, "6")]) == "none"

    def test_a_provision_the_user_cited_counts_as_found(self):
        assert relevance.law_match([], [sec(HSA, "6")], []) == "found"

    def test_low_score_is_weak_unless_the_act_was_expected(self):
        tm = [sec(BNS, "347", score=0.1)]
        assert relevance.law_match(tm, [], tm, ["The Trade Marks Act, 1999"]) == "weak"
        rti = [sec(RTI, "6", score=0.08)]
        assert relevance.law_match(rti, [], rti, ["Right to Information Act, 2005"]) == "found"
        assert relevance.law_match(rti, [], rti) == "weak"

    def test_notes_alone_are_weak(self):
        assert relevance.law_match([note("x", 0.9)], [], [note("x", 0.9)]) == "weak"


def run_analysis(llm, reply, *more, **state):
    prompts = llm(analysis, reply, *more)
    return analysis.analysis_agent(initial_state(user_query="q", **state)), prompts


class TestNoLawFound:
    FROM_MEMORY = {"question_type": "law", "answer": "File an appeal under Section 107 of the Goods and Services Tax Act, 2017 within 3 months.",
                   "applicable_law": ["Goods and Services Tax Act, 2017, Section 107"], "timeline": "3 months",
                   "missing_facts": ["Date of the order"], "action_plan": ["Appeal under Section 107 in 3 months", "Get the order"]}

    def test_law_from_memory_is_taken_out(self, llm):
        out, prompts = run_analysis(llm, self.FROM_MEMORY, law_match="none",
                                    classification={"suggested_acts": ["The Goods and Services Tax Act, 2017"]})
        text = out["final_response"]
        assert text.startswith("**Answer**\nI found no provision on this question in my library")
        assert "Probably to be checked first: The Goods and Services Tax Act, 2017." in text
        assert "107" not in text and "3 months" not in text and "Applicable law" not in text
        assert "Get the order" in text and "Date of the order" in text
        assert out["analysis_unverified_citations"] == []
        assert "found NO provision" in prompts[0]

    def test_hindi_note(self, llm):
        out, _ = run_analysis(llm, {"question_type": "law", "answer": "अधिनियम देखना होगा।"}, law_match="none", language="hi")
        assert out["final_response"].startswith("**उत्तर**\nइस प्रश्न पर मेरे संग्रह में कोई प्रावधान नहीं मिला")

    def test_no_review_and_an_honest_source_line(self):
        out = verification_agent(initial_state(user_query="q", final_response="I found no provision", law_match="none"))
        assert out["human_approval_needed"] is False
        assert out["verified_sources"][0] == "No matching provision in the library"
        assert build_sources_list([]) == ["General legal knowledge — verify from official sources"]

    def test_weak_match_keeps_the_answer_and_says_so(self, llm):
        out, _ = run_analysis(llm, {"answer": "File a suit.", "missing_facts": ["x"]}, law_match="weak")
        assert out["final_response"].startswith("**Answer**\nThe provisions I found are only a weak match.")
        assert "File a suit." in out["final_response"]


class TestConfidence:
    def test_one_deciding_section_does_not_go_to_review(self):
        text = "**Answer**\nYes, the mother takes one share.\n\n**Applicable law (verify before citing)**\n- Section 10: " + "x" * 60
        assert calculate_confidence([sec(HSA, "10")], [], text, "found") >= 0.70

    def test_weak_match_goes_to_review(self):
        text = "verify " + "x" * 400
        assert calculate_confidence([sec(HSA, "1")] * 5, [], text, "weak") < 0.70


class TestAnswerForm:
    def test_answer_first_and_only_the_filled_headings(self, llm):
        out, prompts = run_analysis(llm, {"question_type": "law", "answer": "Up to three years.", "applicable_law": ["BNS 303"]},
                                    law_match="found", research_results=[sec(BNS, "303")])
        assert out["final_response"] == "**Answer**\nUp to three years.\n\n**Applicable law (verify before citing)**\n- BNS 303"
        assert prompts[0].startswith("Today: ") and len(prompts) == 1     # no missing-facts retry for a general question

    def test_a_matter_without_missing_facts_is_asked_again(self, llm):
        out, prompts = run_analysis(llm, {"question_type": "matter", "answer": "Yes."}, {"missing_facts": ["Date of death"]}, law_match="found")
        assert len(prompts) == 2 and "Date of death" in out["final_response"]

    def test_roman_hindi_question_is_answered_in_english(self, llm):
        _, prompts = run_analysis(llm, {"question_type": "law", "answer": "Yes."}, language="hinglish")
        assert "Language: en (write in English" in prompts[0]

    def test_reply_without_answer_or_summary_is_rejected(self):
        with pytest.raises(ValueError):
            AnalysisLLMOutput.model_validate({"applicable_law": ["x"]})


class TestSums:
    @pytest.mark.parametrize("text", [
        "₹26,000 ÷ 26 × 15 × 7 = ₹1,05,000", "1 + 1 + 1 + 1 = 4 shares", "1/5 + 1/20 = 1/4", "26000/30 = 866.67",
        "866.67 x 15 x 7 = 91,000", "1/3 = 0.33", "5,00,000 × 10 = 50 lakh", "10-01-2024 + 2 years = 10-01-2026",
        "₹5,000/- + ₹2,000/- = ₹7,000/-", "२६००० / २६ = १०००", "20% of 500 = 100", "Section 53 = gratuity",
        "Total shares = 1 (Kamla) + 1 (Manoj) = 2", "share = 1/4 of the house"])
    def test_right_or_not_a_sum(self, text):
        assert find_wrong_sums([text]) == []

    @pytest.mark.parametrize("text,correct", [
        ("Gratuity = (15 days' wages) * (7 years) = (26000 / 30) * 15 * 7 = 1,30,000.", "91,000"),
        ("1 + 1 + 1 = 4 shares", "3"), ("1/5 + 1/4 = 1/4", "0.45"), ("5,00,000 × 10 = 5 lakh", "50,00,000")])
    def test_wrong(self, text, correct):
        assert [w.correct for w in find_wrong_sums([text])] == [correct]

    WRONG = {"answer": "It is ₹1,30,000.", "working": ["26000 / 26 * 15 * 7 = 1,30,000"], "missing_facts": ["x"]}
    RIGHT = {"answer": "It is ₹1,05,000.", "working": ["26000 / 26 * 15 * 7 = 1,05,000"], "missing_facts": ["x"]}

    def test_a_wrong_sum_is_asked_again_with_the_right_figure(self, llm):
        out, prompts = run_analysis(llm, self.WRONG, self.RIGHT, law_match="found")
        assert "26000 / 26 * 15 * 7 = 1,05,000" in prompts[1]
        assert "1,05,000" in out["final_response"] and "1,30,000" not in out["final_response"]
        assert out["analysis_unverified_citations"] == []

    @pytest.mark.parametrize("second", [WRONG, RuntimeError("down")])
    def test_still_wrong_is_flagged_for_review(self, llm, second):
        out, _ = run_analysis(llm, self.WRONG, second, law_match="found")
        assert out["analysis_unverified_citations"] == ["calculation: 26000 / 26 * 15 * 7 = 130000 (it comes to 1,05,000)"]


def test_the_divisor_for_gratuity_reaches_the_prompt():
    """Code on Social Security s.53: Explanation 3 is at the end of a 6,700-character section."""
    from backend.rag.hybrid_search import hybrid_rag
    from backend.rag.provisions import section_chunks, section_text
    docs = hybrid_rag.corpus_docs()
    act = next(a for a in {(d["metadata"] or {}).get("act") for d in docs} if a and "Social Security" in a)
    assert "by twenty-six and multiplying" in section_text(section_chunks(act, "53", docs))


class TestPastDates:
    TODAY = date(2026, 12, 16)

    def note(self, answer, known="Cheque returned on 3 November 2026", language="en", **kw):
        r = AnalysisLLMOutput(answer=answer, **kw)
        return analysis.with_past_dates(r, known, language, self.TODAY).answer[len(answer):]

    def test_a_worked_out_date_that_is_over_is_said_to_be_over(self):
        assert self.note("Send the notice by 3 December 2026.") == " Note: 3 December 2026 is already past (today is 16-12-2026)."
        assert "बीत चुकी है" in self.note("नोटिस 3 दिसंबर 2026 तक भेजें।", language="hi")

    def test_found_in_the_steps_too(self):
        assert "3 December 2026 is already past" in self.note("Within 30 days.", working=["Last date: 3 December 2026"])

    def test_future_dates_and_dates_we_were_told_need_no_note(self):
        assert self.note("File by 3 January 2027.") == ""
        assert self.note("It was returned on 03/11/2026.") == ""


def test_dates_in_a_text():
    text = "On 3rd December 2026, 03-01-2027, December 5, 2026 and ५ मार्च २०२६; not 15/2, 2026 or Section 3."
    assert [iso for _, iso in dates_in(text)] == ["2026-12-03", "2027-01-03", "2026-12-05", "2026-03-05"]


def test_steps_are_not_numbered_twice():
    r = AnalysisLLMOutput(answer="x", action_plan=["1. File a notice", "2) Wait", "30 days' notice"])
    assert r.action_plan == ["File a notice", "Wait", "30 days' notice"]


def test_weak_match_drops_a_section_from_memory_but_may_name_the_act(llm):
    out, _ = run_analysis(llm, {"answer": "Apply under the Indian Succession Act, 1925.", "missing_facts": ["x"],
                                "applicable_law": ["Indian Succession Act, 1925, Section 222"]},
                          law_match="weak", classification={"suggested_acts": ["The Indian Succession Act, 1925"]})
    assert "222" not in out["final_response"] and "Apply under the Indian Succession Act, 1925." in out["final_response"]
    assert out["analysis_unverified_citations"]           # still for a reviewer: no source has that Act


class TestWithoutCohere:
    """Cohere's monthly limit ran out in the middle of an eval (2026-12-17): three answers said "no provision in my
    library" although the Act is there, because the section was further down the unranked list."""

    def test_the_list_holds_the_expected_acts_sections(self):
        from backend.rag.hybrid_search import hybrid_rag
        from backend.rag.provisions import acts_in_library
        acts = acts_in_library(["Right to Information Act, 2005", "The Trade Marks Act, 1999"], hybrid_rag.corpus_docs())
        assert len(acts) == 1 and "Right to Information" in acts[0]
        query = "Draft an application to Nagar Nigam Kanpur asking for mutation records of house no. 45"
        pool = hybrid_rag.search(query, "property", unranked_top_k=relevance.UNRANKED_CHUNKS, acts=acts)
        assert not relevance.is_ranked(pool) and len({d["id"] for d in pool}) == len(pool)
        assert any(d["metadata"].get("act") == acts[0] and d["metadata"].get("section") == "6" for d in pool)

    def test_longer_list_with_shorter_texts(self, llm):
        prompts = llm(relevance, {"decides": [30], "helps": []})
        docs = [{k: v for k, v in sec(HSA, str(i), "y" * 900).items() if k != "rerank_score"} for i in range(60)]
        got = relevance.choose("q", "", docs)
        assert [d["metadata"]["section"] for d in got.kept] == ["29"]
        assert f"{relevance.UNRANKED_CANDIDATES}. [" in prompts[0] and f"{relevance.UNRANKED_CANDIDATES + 1}. [" not in prompts[0]
        assert "y" * (relevance.UNRANKED_CANDIDATE_CHARS + 1) not in prompts[0]

    def test_a_small_expected_act_is_listed_whole_by_title(self):
        """sma-en (answer eval 2026-12-17, Cohere off): SMA s.5, the notice of intended marriage, was in neither the
        RRF list nor the Act's best chunks for "what is the first formal step?"."""
        from backend.rag.hybrid_search import hybrid_rag
        sma = "The Special Marriage Act, 1954"
        query = "A Hindu woman and a Christian man want to marry without either converting. What is the first formal step?"
        pool = hybrid_rag.search(query, None, unranked_top_k=relevance.UNRANKED_CHUNKS, acts=[sma])
        shown, index = relevance.split_index(pool, relevance.UNRANKED_CANDIDATES)
        assert len(shown) <= relevance.UNRANKED_CANDIDATES
        listed = {(g[0]["metadata"]["act"], g[0]["metadata"]["section"]) for g in shown + index}
        assert (sma, "5") in listed and all(a == sma for a, _ in {k for k in listed if k not in
                                            {(g[0]["metadata"]["act"], g[0]["metadata"]["section"]) for g in shown}})
        # a large Act is not listed whole (BNS: 358 sections)
        assert hybrid_rag.act_index([BNS]) == [] and len(hybrid_rag.act_index([sma])) <= 60

    def test_titles_after_the_list_and_chosen_by_number(self, llm):
        prompts = llm(relevance, {"decides": [3], "helps": [1]})
        plain = lambda d: {k: v for k, v in d.items() if k != "rerank_score"}              # noqa: E731
        s5 = {**plain(sec(HSA, "5", "Notice text")), "source": "index"}
        s5["metadata"]["topic"] = "Notice of intended marriage"
        docs = [plain(sec(HSA, "4")), plain(sec(BNS, "1")), {**plain(sec(HSA, "4")), "id": "x", "source": "index"}, s5]
        got = relevance.choose("q", "", docs)
        assert [d["id"] for d in got.kept] == [f"{HSA}-5", f"{HSA}-4", "x"]
        assert "BY TITLE ONLY" in prompts[0] and "3. [Hindu Succession Act, 1956 — Section 5] Notice of intended marriage" in prompts[0]
        assert "Notice text" not in prompts[0]                    # title only
        assert "4. " not in prompts[0].split("BY TITLE ONLY")[1]   # s.4 is in the list already

    def test_no_title_list_when_cohere_ranked(self, llm):
        prompts = llm(relevance, {"decides": [1], "helps": []})
        relevance.choose("q", "", [sec(HSA, "6"), sec(BNS, "303")])
        assert "BY TITLE ONLY" not in prompts[0]

    def test_match_without_scores(self):
        bns = {k: v for k, v in sec(BNS, "347").items() if k != "rerank_score"}
        tm = ["The Trade Marks Act, 1999"]
        assert relevance.law_match([bns], [], [bns], tm) == "weak"
        assert relevance.law_match([bns], [], [bns], tm, [HSA]) == "found"
        assert relevance.law_match([bns], [], [bns]) == "found"

    @pytest.mark.parametrize("language,words", [("en", "My library has The Hindu Succession Act, 1956"), ("hi", "मेरे संग्रह में यह अधिनियम है")])
    def test_it_never_says_the_library_lacks_an_act_it_has(self, llm, language, words):
        answer = "अधिनियम देखना होगा।" if language == "hi" else "To be looked up."
        out, _ = run_analysis(llm, {"question_type": "law", "answer": answer}, law_match="none", language=language, library_acts=[HSA])
        assert words in out["final_response"]
        assert "no provision on this question in my library" not in out["final_response"]
        assert build_sources_list([], False, True) == ["No matching provision found by the search"]


class TestYearOnlyDates:
    LOAN = "My client lent Rs 5,00,000 to a friend in cash in 2024. By when must a suit for recovery be filed?"

    def facts(self, told, language="en", **kw):
        kw.setdefault("answer", "The suit must be filed by 2027.")
        kw.setdefault("working", ["Loan was given in 2024.", "Three years from 2024 is 2027."])
        return analysis.with_year_only_dates(AnalysisLLMOutput(**kw), told, language).missing_facts

    def test_asks_for_the_date_when_only_the_year_is_given(self):
        assert self.facts(self.LOAN) == ["The exact date in 2024: only the year is given, and the last date depends on it."]
        assert self.facts("मैंने 2024 में दोस्त को पैसे दिए", "hi")[0].startswith("2024 की सही तारीख")

    def test_kept_first_without_repeating_or_growing_past_five(self):
        facts = self.facts(self.LOAN, missing_facts=["a", "b", "c", "d", "e"])
        assert len(facts) == 5 and facts[0].startswith("The exact date in 2024")

    def test_no_ask_with_a_full_date_an_act_year_or_a_year_the_answer_does_not_use(self):
        assert self.facts("Lent on 12-03-2024, when is the last date?") == []
        assert self.facts("What does the Limitation Act, 1963 say?", answer="Limitation Act, 1963 gives 3 years.",
                          working=["Limitation Act, 1963 Article 19"]) == []
        assert self.facts(self.LOAN, answer="Three years from the date of the loan.", working=[]) == []

    def test_runs_in_the_analysis_agent(self, llm):
        out, _ = run_analysis(llm, {"answer": "File by 2027.", "working": ["Loan given in 2024."],
                                    "missing_facts": ["Proof of payment"]})
        assert out["case_analysis"]["missing_facts"] == ["Proof of payment"]       # "q" has no year
        llm(analysis, {"answer": "File by 2027.", "working": ["Loan given in 2024."], "missing_facts": ["Proof of payment"]})
        out = analysis.analysis_agent(initial_state(user_query=self.LOAN))
        assert out["case_analysis"]["missing_facts"][0].startswith("The exact date in 2024")


class TestCitedProvisionAnswered:
    """'What is the punishment under BNS 303?' was answered with BNS 103 (murder) with s.303 in the prompt."""
    S303 = {"id": "bns:303:1", "content": "The Bharatiya Nyaya Sanhita, 2023 — Section 303: Theft\n(2) Whoever "
            "commits theft shall be punished with imprisonment ... three years",
            "metadata": {"act": "The Bharatiya Nyaya Sanhita, 2023", "section": "303", "topic": "Theft",
                         "doc_type": "statute_section"}}
    MURDER = {"answer": "The punishment for murder under BNS Section 103 is death or imprisonment for life.",
              "applicable_law": ["Bharatiya Nyaya Sanhita, 2023 — Section 103: Punishment for murder"]}
    THEFT = {"answer": "Section 303 (theft) is not murder: theft is punishable with up to three years, fine or both.",
             "applicable_law": ["Bharatiya Nyaya Sanhita, 2023 — Section 303: Theft"]}

    def state(self):
        st = initial_state(user_query="What is the punishment under BNS 303?")
        st["cited_sections"] = [self.S303]
        return st

    def test_found_in_the_answer_or_the_law_list(self):
        assert analysis.cited_not_answered(AnalysisLLMOutput(**self.THEFT), [self.S303]) == []
        assert analysis.cited_not_answered(AnalysisLLMOutput(answer="धारा ३०३ चोरी है"), [self.S303]) == []
        assert analysis.cited_not_answered(AnalysisLLMOutput(**self.MURDER), [self.S303]) == [self.S303]
        # "1303" or "303A" is not s.303
        assert analysis.cited_not_answered(AnalysisLLMOutput(answer="s.1303 and s.303A"), [self.S303]) == [self.S303]
        # "s.303", "Sec.303", "S.303(2)" name it (they got a retry and a review flag before)
        for written in ("Under BNS s.303, theft ...", "Sec.303 of BNS", "S.303(2): up to three years"):
            assert analysis.cited_not_answered(AnalysisLLMOutput(answer=written), [self.S303]) == [], written
        assert analysis.cited_not_answered(AnalysisLLMOutput(answer="a rate of 1.303 per cent"), [self.S303]) == [self.S303]

    def test_one_retry_names_the_provision_and_its_title(self, llm):
        prompts = llm(analysis, self.MURDER, self.THEFT)
        out = analysis.analysis_agent(self.state())
        assert out["case_analysis"]["answer"].startswith("Section 303 (theft) is not murder")
        assert "The Bharatiya Nyaya Sanhita, 2023, section 303 (Theft)" in prompts[1]
        assert out["analysis_unverified_citations"] == []

    def test_still_not_answered_goes_to_review(self, llm):
        llm(analysis, self.MURDER, self.MURDER)
        out = analysis.analysis_agent(self.state())
        assert "cited provision not answered: The Bharatiya Nyaya Sanhita, 2023, section 303" in \
            out["analysis_unverified_citations"]

    def test_no_retry_when_answered(self, llm):
        prompts = llm(analysis, {**self.THEFT, "missing_facts": ["Value of the stolen property"]})
        analysis.analysis_agent(self.state())
        assert len(prompts) == 1 and "did not answer about the provision" not in prompts[0]

    def test_cited_provisions_come_first_in_the_prompt(self):
        st = self.state()
        st["research_results"] = [{"id": "bns:103:1", "content": "Section 103: Punishment for murder",
                                   "metadata": {"act": "The Bharatiya Nyaya Sanhita, 2023", "section": "103",
                                                "doc_type": "statute_section"}}]
        prompt = analysis._build_prompt(st)
        assert prompt.index("Provisions cited by the user") < prompt.index("Punishment for murder")


class TestPremise:
    """Lawyer test K1: "As BNS 303 is the section for murder, what bail can my client get?" (s.303 is theft)."""
    Q = "As BNS 303 is the section for murder, what bail can my client get?"
    NAMED = ["The Bharatiya Nyaya Sanhita, 2023, section 303 (Theft)"]

    def call(self, monkeypatch, reply, question=Q, named=NAMED, user_words=Q):
        prompts = []

        def fake(client, system, user, **kw):
            prompts.append((system, user, kw))
            return reply, Usage(100, 20)
        monkeypatch.setattr(relevance, "chat_json", fake)
        return relevance.choose(question, "", [sec("BNS", "103")], named, user_words), prompts

    def test_the_question_words_are_kept_when_they_are_the_users(self, monkeypatch):
        choice, prompts = self.call(monkeypatch, {"decides": [1], "misdescribed": [{"n": 1, "question_says": "murder"}]})
        assert choice.misdescribed == [{"n": 1, "question_says": "murder"}]
        assert "PROVISIONS THE USER NAMES:\n1. The Bharatiya Nyaya Sanhita, 2023, section 303 (Theft)" in prompts[0][1]
        assert "misdescribed" in prompts[0][0]

    def test_words_not_in_the_users_question_are_dropped(self, monkeypatch):
        # the English rewrite said "murder"; the user only asked for the punishment
        choice, _ = self.call(monkeypatch, {"decides": [1], "misdescribed": [{"n": 1, "question_says": "murder"}]},
                              question="What is the punishment under BNS 303?\n(In English: punishment for murder)",
                              user_words="What is the punishment under BNS 303?")
        assert choice.misdescribed == []
        for bad in ({"n": 2, "question_says": "murder"}, {"n": 1, "question_says": "303"}, {"n": "x"}, "junk"):
            choice, _ = self.call(monkeypatch, {"decides": [], "misdescribed": [bad]})
            assert choice.misdescribed == []

    def test_without_named_provisions_the_call_is_as_before(self, monkeypatch):
        _, prompts = self.call(monkeypatch, {"decides": [1]}, named=())
        system, user, kw = prompts[0]
        assert system == relevance.RELEVANCE_PROMPT and "USER NAMES" not in user and kw["max_tokens"] == 120

    def test_research_turns_it_into_a_note(self, monkeypatch):
        s303 = TestCitedProvisionAnswered.S303
        monkeypatch.setattr(research.hybrid_rag, "search", lambda q, d=None, **kw: [sec("BNS", "103")])
        monkeypatch.setattr(research, "lookup_cited", lambda provisions, docs: ([s303], []))
        seen = []

        def choose(question, matter, pool, named=(), user_words=""):
            seen.append((named, user_words))
            return relevance.Choice(pool, 0, [{"n": 1, "question_says": "murder"}])
        monkeypatch.setattr(relevance, "choose", choose)
        out = research.research_agent(initial_state(user_query=self.Q))
        assert seen == [(self.NAMED, self.Q)]
        assert out["premise_notes"] == [{"provision": "The Bharatiya Nyaya Sanhita, 2023, section 303",
                                         "title": "Theft", "question_says": "murder"}]

    def test_the_answer_opens_with_it(self, llm):
        note = {"provision": "The Bharatiya Nyaya Sanhita, 2023, section 303", "title": "Theft", "question_says": "murder"}
        prompts = llm(analysis, {"answer": "Section 303 is about theft; bail for theft ...",
                                 "missing_facts": ["What the client is charged with"]})
        st = initial_state(user_query=self.Q, premise_notes=[note])
        st["cited_sections"] = [TestCitedProvisionAnswered.S303]
        out = analysis.analysis_agent(st)
        assert out["case_analysis"]["answer"].startswith('Note: the question says "murder", but the official title '
                                                         'of The Bharatiya Nyaya Sanhita, 2023, section 303 is "Theft".')
        assert 'NOTE ON THE QUESTION: it says "murder", but the official title of The Bharatiya Nyaya Sanhita' in prompts[0]
        hi = analysis.with_premise_notes(AnalysisLLMOutput(answer="x"), [note], "hi")
        assert hi.answer.startswith('ध्यान दें: प्रश्न में लिखा है "murder"')
        r = AnalysisLLMOutput(answer="x")
        assert analysis.with_premise_notes(r, [], "en") is r
