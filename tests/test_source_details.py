"""
Citation cards under an answer (2026-12-24, owner: "a little more detail in the citation"): Act, section, title,
what NyayMitra's copy says about the status, where the text comes from and its opening words. All from the corpus
document, never from the model. Free tests.
"""
from backend.agents.verification import MAX_SOURCES, verification_agent
from backend.state import initial_state
from backend.utils.sources import MAX_EXCERPT_CHARS, source_detail, source_details

NI = "The Negotiable Instruments Act, 1881"
UP = "The Uttar Pradesh Regulation of Urban Premises Tenancy Act, 2021"


def section(act, number, title, text, **meta):
    return {"id": f"{act}-{number}", "content": f"{act} — Section {number}: {title}\n{text}",
            "metadata": {"act": act, "section": number, "topic": title, "doc_type": "statute_section",
                         "jurisdiction": "IN", "source_name": "India Code print", **meta}}


S138 = section(NI, "138", "Dishonour of cheque for insufficiency, etc., of funds in the account",
               "Where any cheque drawn by a person on an account maintained by him with a banker ... " * 6)
S8 = section(UP, "8", "Rent payable",
             "[NOTE: Allahabad High Court ... para 110: ss. 8, 9, 10, 38 and 42 of this Act declared ultra vires.]\n"
             "The rent payable in respect of a premises shall be the rent agreed.", jurisdiction="IN-UP")


def test_card_of_a_section():
    card = source_detail(S138)
    assert card["label"] == "Negotiable Instruments Act, 1881 — Section 138"
    assert (card["kind"], card["act"], card["section"]) == ("provision", "Negotiable Instruments Act, 1881", "138")
    assert card["title"] == "Dishonour of cheque for insufficiency, etc., of funds in the account"
    assert card["excerpt"].startswith("Where any cheque drawn") and "Section 138:" not in card["excerpt"]
    assert len(card["excerpt"]) <= MAX_EXCERPT_CHARS + 2 and card["excerpt"].endswith("…")
    assert card["version"] == "India Code print"
    # nothing is claimed about the status when the copy says nothing
    assert card["notes"] == [] and card["repealed_by"] == ""


def test_a_court_note_is_shown_and_kept_out_of_the_opening_words():
    card = source_detail(S8)
    assert card["notes"] == ["Allahabad High Court ... para 110: ss. 8, 9, 10, 38 and 42 of this Act declared ultra vires."]
    assert card["excerpt"] == "The rent payable in respect of a premises shall be the rent agreed."
    assert card["jurisdiction"] == "IN-UP" and card["label"].endswith("[UP only]")


def test_repealed_summary():
    doc = {"content": "Section 420 IPC / Section 318 BNS - Cheating: Whoever cheats ... [Repealed from 1-7-2024]",
           "metadata": {"act": "The Indian Penal Code, 1860", "section": "420", "doc_type": "ipc_section",
                        "repealed_by": "The Bharatiya Nyaya Sanhita, 2023", "repealed_from": "2024-07-01"}}
    card = source_detail(doc)
    assert card["kind"] == "old_ipc" and card["repealed_by"] == "Bharatiya Nyaya Sanhita, 2023"
    assert card["repealed_from"] == "2024-07-01" and "Repealed" not in card["excerpt"]


def test_one_card_per_source_label_in_order():
    part2 = {**S138, "id": "x", "content": f"{NI} — Section 138: Dishonour (part 2/3)\nmore text"}
    cards = source_details([S138, S8, part2], limit=MAX_SOURCES)
    assert [c["section"] for c in cards] == ["138", "8"]
    assert len(source_details([section(NI, str(i), "t", "x") for i in range(20)], limit=3)) == 3


def test_verification_gives_a_card_for_each_corpus_source():
    st = initial_state(user_query="cheque bounce")
    st.update(final_response="**Answer**\nSection 138 applies.", research_results=[S138, S8], law_match="found")
    out = verification_agent(st)
    assert [c["label"] for c in out["source_details"]] == out["verified_sources"][:2]
    assert out["source_details"][1]["notes"]


def test_no_cards_without_corpus_sources():
    st = initial_state(user_query="GST registration")
    st.update(final_response="**Answer**\nNothing found.", law_match="none")
    out = verification_agent(st)
    assert out["source_details"] == [] and out["verified_sources"]          # the "no provision" line, not a card
