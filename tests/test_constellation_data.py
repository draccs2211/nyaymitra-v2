"""
The home page constellation must show exactly the corpus's real sections.
Fails when data/legal_corpus changed without re-running scripts/build_constellation.py.
"""
import json
from pathlib import Path

from scripts.build_constellation import OUT, SHORT, build


def test_constellation_file_matches_corpus():
    assert json.loads(Path(OUT).read_text(encoding="utf-8")) == build(), \
        "run: python -m scripts.build_constellation"


def test_every_act_has_a_short_name():
    assert {a["title"] for a in build()["acts"]} <= set(SHORT)
