"""
Free legal aid eligibility (LSA 1987 s.12) as stated by the curated note and the DLSA MCP server: every
category of s.12 is enough on its own, and the income limit (clause (h)) has no invented fixed amount.
Answer eval 2026-12-07 (lsa12-hi): the old note's "income below Rs 3 lakh" made a woman's legal aid
depend on income. No paid APIs. Run: pytest tests/test_legal_aid_note.py -v
"""
import json
import re
from pathlib import Path

from backend.mcp_servers.dlsa_mcp import NALSA_INFO

FIXED_AMOUNT = re.compile(r"(?i)(₹|rs\.?)\s*\d|\blakh\b")


def legal_aid_note():
    rows = [json.loads(line) for line in
            Path("data/legal_corpus/curated_summaries.jsonl").read_text(encoding="utf-8").splitlines() if line]
    [row] = [r for r in rows if r["metadata"].get("topic") == "legal_aid"]
    return row["content"]


def test_note_keeps_categories_apart_and_has_no_fixed_income_amount():
    note = legal_aid_note()
    assert "ANY ONE of the categories" in note and "applies only to category (h)" in note
    assert "(c) a woman or a child" in note
    assert not FIXED_AMOUNT.search(note)


def test_note_categories_match_the_act():
    """Each clause (a)-(h) the note names exists in s.12 of the Act text in the corpus."""
    act = Path("data/legal_corpus/legal_services_1987.md").read_text(encoding="utf-8")
    s12 = act.split("## Section 12 ")[1].split("## Section 13 ")[0]
    for clause in "abcdefgh":
        assert f"({clause})" in s12 and f"({clause})" in legal_aid_note()


def test_dlsa_server_eligibility_has_no_fixed_income_amount():
    items = NALSA_INFO["eligibility"]
    assert not any(FIXED_AMOUNT.search(i) for i in items)
    assert any("Women and children, whatever their income" in i for i in items)
    assert [re.search(r"s\.12\((\w)\)", i).group(1) for i in items] == list("abcdefgh")
