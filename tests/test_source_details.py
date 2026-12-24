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


IT = "The Information Technology Act, 2000"


def it_part(n, text):
    doc = section(IT, "66A", "Punishment for sending offensive messages through communication service, etc.", text)
    doc["id"] = f"it-66A-{n}"
    doc["content"] = doc["content"].replace("etc.\n", f"etc. (part {n}/3)\n", 1)
    return doc


IT_PARTS = [it_part(1, "Any person who sends, by means of a computer resource or a communication device ..."),
            it_part(2, "(c) any electronic mail or electronic mail message ..."),
            it_part(3, "Explanation.--For the purposes of this section ...\n[India Code footnote to section 66A: "
                       "Section 66A has been struck down by Supreme Court's Order dated 24th March, 2015.]")]


def test_a_note_in_another_part_of_the_section_is_shown():
    """IT Act s.66A (corpus, 2026-12-24): the struck-down footnote is in the last of three chunks;
    the search may give the first one only."""
    card = source_details([IT_PARTS[0]], MAX_SOURCES, corpus=[*IT_PARTS, S138])[0]
    assert card["notes"] == ["India Code footnote to section 66A: Section 66A has been struck down by "
                             "Supreme Court's Order dated 24th March, 2015."]
    assert card["excerpt"].startswith("Any person who sends")       # opening words from the first part


def test_verification_reads_the_whole_section_from_the_corpus(monkeypatch):
    from backend.agents import verification
    monkeypatch.setattr(verification, "_corpus", lambda: [*IT_PARTS, S138])
    st = initial_state(user_query="offensive message")
    st.update(final_response="**Answer**\nSection 66A.", research_results=[IT_PARTS[1]], law_match="found")
    out = verification.verification_agent(st)
    assert "struck down" in out["source_details"][0]["notes"][0]
    assert out["source_details"][0]["excerpt"].startswith("Any person who sends")


def test_the_card_shows_the_short_source_name():
    doc = section(NI, "138", "Dishonour", "Where any cheque ...",
                  source_name="India Code-format text ..., from a PDF supplied by the owner; check later",
                  source_short="India Code-format print, including the 2018 amendments")
    assert source_detail(doc)["version"] == "India Code-format print, including the 2018 amendments"
    assert source_detail(S138)["version"] == "India Code print"          # no short name: the full one


def test_every_act_file_has_a_short_source_name_for_lawyers():
    from pathlib import Path
    for path in sorted(Path("data/legal_corpus").glob("*.md")):
        if path.name == "README.md":
            continue
        header = path.read_text(encoding="utf-8").split("---")[1]
        short = [line.split(":", 1)[1].strip() for line in header.splitlines() if line.startswith("source_short:")]
        assert len(short) == 1 and short[0], path.name
        assert len(short[0]) <= 120, path.name
        # internal notes stay in source_name, not on the lawyer's screen
        assert not any(w in short[0].lower() for w in ("owner", ".py", "not recorded")), path.name
