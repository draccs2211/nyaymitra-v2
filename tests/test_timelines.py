"""
Time limits: the analysis may state only durations from its sources or the user's own
facts; anything else is flagged. Timeline sentences are from real gpt-4o-mini answers
(E2E runs 2026-11-29/30). No paid APIs. Run: pytest tests/test_timelines.py -v
"""
import pytest

from backend.agents import analysis
from backend.state import initial_state
from backend.utils.citations import find_unverified_durations
from tests.test_agent_outputs import analysis_json, fake_openai

SOURCES = ("Section 70. ... the worker has been given one month's notice in writing ...\n"
           "Security deposit: landlord must return the deposit within 30 days of vacating.")


class TestDurations:
    @pytest.mark.parametrize("answer, flagged", [
        ("Legal notice can be sent within 1 week; expect a response within 15 days. "
         "If no response, file a complaint within 2 months.", ["1 week", "15 days", "2 months"]),
        ("Approximately 3-6 months for filing a complaint and potential resolution.", ["3-6 months"]),
        ("कानूनी नोटिस भेजने के बाद 15-30 दिन, शिकायत दर्ज करने में 1-2 महीने लग सकते हैं।", ["15-30 दिन", "1-2 महीने"]),
    ])
    def test_guessed_durations_flagged(self, answer, flagged):
        assert find_unverified_durations([answer], SOURCES) == flagged

    @pytest.mark.parametrize("answer", [
        "The deposit must be returned within 30 days of vacating.",
        "मकान मालिक को 30 दिनों के भीतर डिपॉज़िट लौटानी होगी।",          # Hindi unit, same duration as the source
        "Send a legal notice and ask the lawyer which limitation period applies.",
    ])
    def test_durations_in_sources_pass(self, answer):
        assert find_unverified_durations([answer], SOURCES) == []

    def test_user_facts_count_as_allowed(self):
        told = SOURCES + "\nClient worked 2 years and was dismissed 3 months ago."
        assert find_unverified_durations(["After 2 years of service, dismissed 3 months ago."], told) == []

    def test_range_needs_both_ends(self):
        assert find_unverified_durations(["within 30-45 days"], SOURCES) == ["30-45 days"]

    @pytest.mark.parametrize("answer, sources", [
        ("Send the notice within 30 days of the bank's memo.", "within thirty days of the receipt of information"),
        ("Resided in the district for at least 30 days.", "has resided for a period of not less than thirty days"),
        ("Bail if not charge-sheeted within 180 days.", "a period of one hundred and eighty days"),
        ("within thirty days", "within 30 days"),                       # words in the answer, digits in the source
        ("within 21 days", "within twenty-one days"),
        ("1 month's notice", SOURCES),                                  # "one month's notice" in SOURCES
    ])
    def test_number_words_in_statutes_count(self, answer, sources):
        # statutes write time limits in words (answer eval 2026-12-07: "30 days" flagged against SMA s.5)
        assert find_unverified_durations([answer], sources) == []

    def test_number_words_still_compared_by_value(self):
        assert find_unverified_durations(["within 15 days"], "within thirty days") == ["15 days"]
        assert find_unverified_durations(["within fifteen days"], "within thirty days") == ["15 days"]

    @pytest.mark.parametrize("answer, sources", [
        # answer eval 2026-12-07 (wages-en): Code on Wages s.17
        ("Monthly wages must be paid within seven days of the succeeding month.",
         "before the expiry of the seventh day of the succeeding month"),
        ("within 7 days", "on or before the 7th day"),
        ("within 30 days", "before the thirtieth day"),
        ("within 21 days", "by the twenty-first day"),
        ("within 2 months", "before the end of the second month"),
    ])
    def test_ordinals_in_sources_count(self, answer, sources):
        assert find_unverified_durations([answer], sources) == []

    def test_ordinals_compared_by_value(self):
        assert find_unverified_durations(["within 10 days"], "the seventh day") == ["10 days"]
        assert find_unverified_durations(["within 7 days"], "the seventh month") == ["7 days"]
        assert find_unverified_durations(["within 2 days"], "a second appeal") == ["2 days"]

    def test_numbers_without_units_ignored(self):
        assert find_unverified_durations(["Section 318 and Rs 50,000; step 3."], SOURCES) == []


class TestAnalysis:
    def test_prompt_forbids_guessed_time_limits(self):
        assert "Never invent durations, deadlines, limitation periods" in analysis.SYSTEM_PROMPT
        assert "realistic procedural timeline" not in analysis.SYSTEM_PROMPT

    def test_guessed_timeline_flagged_user_facts_not(self, monkeypatch):
        monkeypatch.setattr(analysis, "OpenAI", fake_openai(analysis_json(
            summary="Ramesh was dismissed after 2 years of service without notice.",
            timeline="Approximately 3-6 months for filing a complaint and resolution.")))
        state = initial_state(user_query="Client worked 2 years and was dismissed without notice",
                              research_results=[{"id": "1", "content": SOURCES, "metadata": {}}])
        out = analysis.analysis_agent(state)
        assert "3-6 months" in out["analysis_unverified_citations"]
        assert not any("2 years" in u for u in out["analysis_unverified_citations"])

    def test_facts_sheet_durations_allowed(self, monkeypatch):
        monkeypatch.setattr(analysis, "OpenAI", fake_openai(analysis_json(
            summary="Employed for 3 years; dismissed last month.", timeline="")))
        state = initial_state(user_query="what are his remedies?",
                              case_facts={"summary": "", "items": [{"category": "dates", "text": "Worked 3 years"}]},
                              research_results=[{"id": "1", "content": SOURCES, "metadata": {}}])
        out = analysis.analysis_agent(state)
        assert not any("3 years" in u for u in out["analysis_unverified_citations"])


class TestWorkedOutDurations:
    """A duration from the sources times a number from the sources or the question (irc70 answer, 2026-12-17)."""
    SOURCE = "compensation which shall be equivalent to fifteen days' average pay for every completed year"
    TOLD = "Client 3 saal se factory mein kaam kar raha tha"

    def test_the_right_product_passes(self):
        answer = "4. Compensation for 3 years = 15 days' average pay * 3 = 45 days' average pay."
        assert find_unverified_durations([answer], self.SOURCE + "\n" + self.TOLD) == []
        assert find_unverified_durations(["15 days × 3 years = 45 days"], self.SOURCE + "\n" + self.TOLD) == []
        assert find_unverified_durations(["Total: 45 days", "15 days x 3 = 45 days"],
                                         self.SOURCE + "\n" + self.TOLD) == []

    def test_a_wrong_product_is_flagged(self):
        assert find_unverified_durations(["15 days * 3 = 60 days"], self.SOURCE + "\n" + self.TOLD) == ["60 days"]

    def test_a_multiplier_from_nowhere_is_flagged(self):
        assert find_unverified_durations(["15 days * 7 = 105 days"], self.SOURCE + "\n" + self.TOLD) == ["105 days"]

    def test_a_base_period_from_nowhere_is_flagged(self):
        assert find_unverified_durations(["20 days * 3 = 60 days"], self.SOURCE + "\n" + self.TOLD) == ["20 days", "60 days"]

    def test_roman_hinglish_units_count(self):
        assert find_unverified_durations(["After 3 years of service"], self.TOLD) == []
        assert find_unverified_durations(["notice 15 din mein bhejein"], "within thirty days") == ["15 din"]
