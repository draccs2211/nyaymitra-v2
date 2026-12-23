"""
Act-level citation guard: Acts named in an answer must be in the research sources.
Sentences below are from real gpt-4o-mini answers (E2E run 2026-11-29). No paid APIs.
Run: pytest tests/test_citations_acts.py -v
"""
import json

import pytest

from backend.utils.citations import find_act_mentions, find_unverified_acts, research_context
from backend.state import initial_state
from tests.test_agent_outputs import analysis_json, fake_openai

CONTEXT = "\n".join([
    "Source: The Industrial Relations Code, 2020.",
    "No worker employed in any industry ... shall be retrenched by that employer until ...",
    "Source: Code on Wages, 2019.",
    "Source: The Sexual Harassment of Women at Workplace (Prevention, Prohibition and Redressal) Act, 2013.",
    "The Industrial Disputes Act, 1947 has been repealed and replaced by the Industrial Relations Code, 2020.",
    "Source: Uttar Pradesh Urban Buildings (Regulation of Letting, Rent and Eviction) Act, 1972.",
    "Source: The Right to Information Act, 2005.",
])


class TestMentions:
    def test_names_and_years(self):
        got = [(m.name, m.year) for m in find_act_mentions(
            "Under the Code on Wages, 2019 and the Limitation Act 1963. Consider the Code of Civil Procedure.")]
        assert got == [("Code on Wages", "2019"), ("Limitation Act", "1963"), ("Code of Civil Procedure", None)]

    def test_brackets_and_commas_inside_title(self):
        [m] = find_act_mentions("UP Urban Buildings (Regulation of Letting, Rent and Eviction) Act, 1972 applies.")
        assert m.name.startswith("UP Urban Buildings") and m.name.endswith("Act") and m.year == "1972"

    def test_bare_code_is_not_an_act(self):
        assert find_act_mentions("Under the Code, the employer must pay.") == []

    @pytest.mark.parametrize("text", [
        "Under Section 35 of This Act, a complaint may be filed.",      # answer eval 2026-12-06
        "The said Act requires notice.", "Such Act applies only in UP.", "Any Act of Parliament",
        "That Code allows an appeal.",
    ])
    def test_references_back_are_not_act_names(self, text):
        assert find_act_mentions(text) == []

    def test_reference_word_before_a_real_title_is_dropped(self):
        [m] = find_act_mentions("This Consumer Protection Act, 2019 replaced the earlier law.")
        assert (m.name, m.year) == ("Consumer Protection Act", "2019")

    def test_hindi(self):
        [m] = find_act_mentions("उपभोक्ता संरक्षण अधिनियम, 2019 के तहत शिकायत करें।")
        assert m.hindi and m.year == "2019"


class TestUnverifiedActs:
    @pytest.mark.parametrize("answer", [
        "- The Industrial Disputes Act, 1947 - relevant for wrongful dismissal.",      # in sources (repealed: fix 3)
        "- The Industrial Relations Code, 2020 - Section 70 outlines conditions.",
        "File under the RTI Act, 2005.",                                                 # initials
        "Section 70 of the IR Code applies.",
        "- UP Urban Buildings Act: यदि मकान मालिक 30 दिनों के भीतर ...",                   # shorter title, no year
        "Under the Code on Wages, 2019, wages must be paid.",
        "The POSH Act, 2013 requires an Internal Committee.",                            # popular short name + year
        "Sexual Harassment of Women at Workplace Act applies.",
        "Under the Code, an employer must pay.",
    ])
    def test_acts_in_sources_pass(self, answer):
        assert find_unverified_acts([answer], CONTEXT) == []

    @pytest.mark.parametrize("answer, flagged", [
        ("- The Shops and Establishments Act, 1953 - may provide additional protections.",
         ["Shops and Establishments Act, 1953"]),
        ("Consider the Limitation Act, 1963 and the Code of Civil Procedure.",
         ["Limitation Act, 1963", "Code of Civil Procedure"]),
        # Hindi names are checked by year only; 1986 matches no source Act (the 1986 Act was repealed)
        ("उपभोक्ता संरक्षण अधिनियम, 1986 के तहत शिकायत करें।", ["उपभोक्ता संरक्षण अधिनियम, 1986"]),
        ("The Industrial Relations Code, 2019 applies.", ["Industrial Relations Code, 2019"]),   # wrong year
    ])
    def test_acts_not_in_sources_flagged(self, answer, flagged):
        assert find_unverified_acts([answer], CONTEXT) == flagged

    def test_no_acts_no_flags(self):
        assert find_unverified_acts(["Send a legal notice and wait 15 days."], CONTEXT) == []


def test_research_context_includes_act_titles():
    state = initial_state(research_results=[
        {"id": "1", "content": "No worker ... shall be retrenched", "metadata": {"act": "The Industrial Relations Code, 2020"}}])
    assert "Source: The Industrial Relations Code, 2020." in research_context(state)


def test_case_law_snippets_do_not_verify_sections():
    """A judgment's headline naming 'section 138' is not the statute: the guard still flags it (Kanoon = discovery)."""
    from backend.utils.citations import find_unverified_citations
    state = initial_state(kanoon_cases=[{
        "title": "A v B", "court": "Supreme Court", "url": "https://indiankanoon.org/doc/1/",
        "snippet": "complaint under section 138 of the Negotiable Instruments Act within 30 days"}])
    context = research_context(state)
    assert "section 138" not in context
    assert find_unverified_citations(["File a complaint under Section 138."], context) == ["138"]


def test_analysis_flags_act_missing_from_sources(monkeypatch):
    from backend.agents import analysis
    monkeypatch.setattr(analysis, "OpenAI", fake_openai(analysis_json(
        applicable_law=["The Shops and Establishments Act, 1953 - may apply",
                        "The Industrial Relations Code, 2020 - Section 70"])))
    state = initial_state(user_query="fired without notice", research_results=[
        {"id": "1", "content": "Section 70. No worker ... shall be retrenched",
         "metadata": {"act": "The Industrial Relations Code, 2020", "doc_type": "statute_section"}}])
    out = analysis.analysis_agent(state)
    assert "Shops and Establishments Act, 1953" in out["analysis_unverified_citations"]
    assert not any("Industrial Relations" in c for c in out["analysis_unverified_citations"])


class TestSectionNumbers:
    @pytest.mark.parametrize("text, numbers", [
        ("Check the dismissal circumstances.\n3. File a complaint.", set()),       # numbered list, not s. 3
        ("Collect pay slips.\n2. Send notice", set()),
        ("Under s.70 and s. 2(zh) of the Code", {"70", "2"}),
        ("Section 318 BNS and Sec. 25F", {"318", "25F"}),
        ("धारा 318 के अंतर्गत", {"318"}),
        ("Article 21 of the Constitution", {"21"}),
    ])
    def test_cited_numbers(self, text, numbers):
        from backend.utils.citations import cited_numbers
        assert cited_numbers(text) == numbers


class TestHindiActNames:
    NO_ACTS = "Section 406 IPC / Section 316 BNS - Criminal breach of trust: imprisonment up to 3 years."

    def test_transliterated_act_without_sources_flagged(self):
        # 2026-12-01 live run: "रेंट कंट्रोल एक्ट" with sources naming no Act
        answer = "- रेंट कंट्रोल एक्ट - किरायेदार रेंट कंट्रोल कोर्ट में शिकायत कर सकता है।"
        flagged = find_unverified_acts([answer], self.NO_ACTS)
        assert len(flagged) == 1 and flagged[0].endswith("रेंट कंट्रोल एक्ट")

    def test_yearless_hindi_name_passes_when_sources_name_acts(self):
        assert find_unverified_acts(["उपभोक्ता संरक्षण अधिनियम के तहत शिकायत करें।"], CONTEXT) == []

    def test_pin_code_is_not_an_act(self):
        assert find_unverified_acts(["कृपया पिन कोड लिखें।"], self.NO_ACTS) == []


class TestOrderRules:
    """CPC First Schedule citations: checked as (order, rule), roman and arabic alike."""
    CPC = "The Code of Civil Procedure, 1908 — Order XXXIX Rule 1 (O. 39 r. 1): Cases in which temporary injunction may be granted"

    @pytest.mark.parametrize("text,expected", [
        ("Order XXXIX Rules 1 and 2 CPC", {(39, "", "1"), (39, "", "2")}),
        ("O. 39 r. 1", {(39, "", "1")}),
        ("O. XXXIX rr. 1-3", {(39, "", "1"), (39, "", "2"), (39, "", "3")}),
        ("आदेश 39 नियम 2", {(39, "", "2")}),
        ("Order XXXII-A Rule 1", {(32, "-A", "1")}),
        ("Order XI (commercial disputes) Rule 1", {(11, "", "1")}),
        ("Order VII Rule 11(d)", {(7, "", "11")}),
        ("in order to comply with rule 5", set()),
        ("the court order 5 days ago", set()),
    ])
    def test_cited_order_rules(self, text, expected):
        from backend.utils.citations import cited_order_rules
        assert cited_order_rules(text) == expected

    def test_arabic_matches_roman_source(self):
        from backend.utils.citations import find_unverified_citations
        assert find_unverified_citations(["Apply under Order 39 Rule 1 CPC."], self.CPC) == []

    def test_rule_not_in_sources_flagged(self):
        from backend.utils.citations import find_unverified_citations
        flagged = find_unverified_citations(["Order XXXIX Rules 1 and 9 CPC"], self.CPC)
        assert flagged == ["Order XXXIX Rule 9"]

    def test_every_corpus_heading_verifies_itself(self):
        # each CPC rule heading, as the loader writes it, must count as its own source
        import re
        from pathlib import Path
        from backend.utils.citations import cited_order_rules
        text = Path("data/legal_corpus/cpc_1908.md").read_text(encoding="utf-8")
        heads = re.findall(r"^## (Order \S+(?: \(commercial disputes\))? Rule \w+)", text, re.M)
        assert len(heads) > 600
        for h in heads:
            assert len(cited_order_rules(h)) == 1, h


@pytest.mark.parametrize("text,expected", [
    ("As held in Arnesh Kumar v. State of Bihar, arrest is not automatic.",
     ["judgment named: Arnesh Kumar v. State of Bihar"]),
    ("Lalita Kumari versus Govt. of U.P. made registration mandatory.",
     ["judgment named: Lalita Kumari versus Govt. of U.P."]),
    ("Summons under Order V Rule 1 CPC.", []),          # Roman V is not "v."
    ("An injunction under Order XXXIX Rule 1.", []),
    ("A landlord v. tenant dispute.", []),               # lower-case words are not parties
    ("Section 138 of the Negotiable Instruments Act, 1881.", []),
])
def test_case_names_flagged(text, expected):
    from backend.utils.citations import find_case_names
    assert find_case_names([text]) == expected


def test_hindi_case_name_flagged():
    from backend.utils.citations import find_case_names
    out = find_case_names(["अर्नेश कुमार बनाम बिहार राज्य के निर्णय के अनुसार"])
    assert len(out) == 1 and "बनाम" in out[0]


SCST = "The Scheduled Castes and the Scheduled Tribes (Prevention of Atrocities) Act, 1989, section 3."


@pytest.mark.parametrize("answer", [
    "Under the SC/ST Act, section 3(1)(r) applies.",
    "Under the SC/ST (Prevention of Atrocities) Act, 1989, an FIR is registered.",
    "The Scheduled Castes and the Scheduled Tribes (Prevention of Atrocities) Act, 1989 applies.",
])
def test_sc_st_act_short_names_match_full_title(answer):
    # the title has "and the" inside; "SC/ST" abbreviates runs of its words
    assert find_unverified_acts([answer], SCST) == []


def test_sc_st_title_does_not_open_other_acts():
    assert find_unverified_acts(["Under the IT Act, s.66."], SCST) == ["IT Act"]
    assert find_unverified_acts(["Under the Arms Act, 1959."], SCST) == ["Arms Act, 1959"]
    # a capitalised sentence start before "and the" is not part of a title
    assert [m.name for m in find_act_mentions("Read Rules and the Limitation Act")] == ["Limitation Act"]


# "BNS 483": a number glued to an Act's short form is checked against that Act (live run 2026-12-22 wrote
# "BNS 483" for BNSS 483, and the guard, which only read "section N", let it through)
SHORT_CTX = ("Source: The Bharatiya Nyaya Sanhita, 2023.\nThe Bharatiya Nyaya Sanhita, 2023 — Section 303: Theft\n"
             "Source: The Bharatiya Nagarik Suraksha Sanhita, 2023.\n"
             "The Bharatiya Nagarik Suraksha Sanhita, 2023 — Section 483: Special powers of High Court regarding bail\n"
             "Source: The Indian Penal Code, 1860.\nThe Indian Penal Code, 1860 — Section 379: Punishment for theft")


@pytest.mark.parametrize("answer,flagged", [
    ("The High Court may grant bail under BNS 483.", ["BNS 483"]),      # BNSS section under the BNS
    ("Theft is BNS 303; see also BNS 304.", ["BNS 304"]),               # BNS in the sources, 304 is not
    ("IPC 420 no longer applies.", ["IPC 420"]),
    ("CrPC 483 gave the same power.", ["CrPC 483"]),                    # not a source Act, number is BNSS's
    ("Bail under BNSS 483 or B.N.S.S. section 483.", []),
    ("BNS s. 303(2) and IPC 379 punish theft.", []),
    ("The BNS 2023 replaced the IPC; dial 112 or pay INR 500.", []),    # a year, a phone number, an amount
])
def test_short_form_citations(answer, flagged):
    from backend.utils.citations import find_unverified_citations
    assert find_unverified_citations([answer], SHORT_CTX) == flagged


CRPC_CTX = ("Source: The Code of Criminal Procedure, 1973.\nThe Code of Criminal Procedure, 1973 — Section 438: "
            "Direction for grant of bail to person apprehending arrest\n" + SHORT_CTX +
            "\nSource: The Code of Civil Procedure, 1908.\nThe Code of Civil Procedure, 1908 — Section 9: Courts to try all civil suits")


@pytest.mark.parametrize("answer,flagged", [
    # code review 2026-12-23: "CrPC 438" was flagged with s.438 in its own source (CrPC is not the title's initials)
    ("Under CrPC 438 (now BNSS 483) ...", []),
    ("Cr.P.C. 438 and CPC 9 ...", []),
    ("CrPC 439 gave the same power.", ["CrPC 439"]),                   # the CrPC source has no s.439
    ("FIR 303/2025 was lodged at Kotwali.", []),                         # a case number, not BNS 303
])
def test_conventional_short_forms(answer, flagged):
    from backend.utils.citations import find_unverified_short_forms
    assert find_unverified_short_forms([answer], CRPC_CTX) == flagged


def test_short_forms_without_source_acts_are_not_checked():
    from backend.utils.citations import find_unverified_citations
    assert find_unverified_citations(["Under BNS 483 ..."], "Section 483 of some text") == []
