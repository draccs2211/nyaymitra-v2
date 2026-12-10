"""
data/legal_corpus/constitution_of_india.md, made by scripts/constitution_to_md.py from the Legislative
Department pocket edition (as on 1 May 2026): checks that a re-run of the converter kept its shape.
"""
import re
from pathlib import Path

import pytest

FILE = Path("data/legal_corpus/constitution_of_india.md")
ORDINALS = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth",
            "Tenth", "Eleventh", "Twelfth"]


@pytest.fixture(scope="module")
def sections():
    out, cur = {}, None
    for line in FILE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (Preamble|Article \w+|\w+ Schedule)\b(?: — (.*))?$", line)
        if m:
            cur = m.group(1)
            out[cur] = {"title": m.group(2) or "", "body": []}
        elif cur:
            out[cur]["body"].append(line)
    return {k: {"title": v["title"], "body": "\n".join(v["body"]).strip()} for k, v in out.items()}


def test_shape(sections):
    articles = [k for k in sections if k.startswith("Article ")]
    assert len(articles) == 499                   # art. 238: the print omits Part VII wholesale
    assert "Article 238" not in sections
    assert [k for k in sections if k.endswith("Schedule")] == [f"{o} Schedule" for o in ORDINALS]
    assert sections["Preamble"]["body"].startswith("WE, THE PEOPLE OF INDIA")
    assert sections["Article 21"]["title"] == "Protection of life and personal liberty"
    assert sections["Article 21"]["body"].startswith("No person shall be deprived of his life")
    assert sections["Article 243ZH"]["title"]


def test_first_schedule_lists_every_state_and_union_territory(sections):
    body = sections["First Schedule"]["body"]
    states, uts = body.split("II. THE UNION TERRITORIES")
    numbers = [int(n) for n in re.findall(r"^(?:\d\[)*(\d{1,2})\.\]? ", states, re.M)]
    assert numbers == list(range(1, 29))
    assert "28.] Telangana — The territories specified in section 3 of the Andhra Pradesh" in states
    assert "15.] Nagaland" in states and "Jammu and Kashmir —" not in states
    assert re.findall(r"^(?:\d\[)*(\d)\.\]? ", uts, re.M) == [str(n) for n in range(1, 10) if n != 5]
    assert "9. Ladakh — The territories specified in section 3 of the Jammu and Kashmir" in uts
    # each page's footnotes follow its entries (numbers restart on every page)
    assert body.count("Footnotes: 1.") == 10


def test_status_notes_from_the_print(sections):
    for n in ("124A", "124B", "124C"):
        assert sections[f"Article {n}"]["body"].startswith("> This print's footnote:")
    art370 = sections["Article 370"]["body"]
    assert art370.startswith("> Appendix III of this print")
    assert "Declaration under article 370(3)" in art370 and "C.O. 273" in art370
