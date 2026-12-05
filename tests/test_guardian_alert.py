"""
The urgent alert (guardian.IMMEDIATE_LEGAL_REMEDIES) is shown outside the citation guard,
so its provisions are checked here: every BNS / BNSS / PWDVA / HMGA section exists in
data/legal_corpus, CrPC / IPC numbers appear only as "earlier ..." references, and Acts
outside the corpus are marked for verification.
"""
import re
from pathlib import Path

import pytest

from backend.agents.guardian import IMMEDIATE_LEGAL_REMEDIES, NOT_IN_CORPUS, build_lawyer_alert

CORPUS = Path("data/legal_corpus")
ACT_FILES = {"BNS": "bns_2023.md", "BNSS": "bnss_2023.md",
             "PWDVA 2005": "domestic_violence_2005.md", "HMGA 1956": "hindu_minority_guardianship_1956.md",
             "POCSO 2012": "pocso_2012.md"}
CITE = re.compile(r"Sections? ([\d][\d ,\-and]*?) (BNSS|BNS|PWDVA 2005|HMGA 1956|POCSO 2012)\b")
# CPC First Schedule: "Order XXXIX Rules 1-2 CPC" -> corpus "## Order XXXIX Rule 1 — ..."
ORDER_CITE = re.compile(r"Order ([IVXL]+(?:-A)?) Rules? ([\d][\d ,\-and]*?) CPC\b")


def _sections(file: str) -> dict:
    out = {}
    for line in (CORPUS / file).read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## Section (\d+[A-Z]?) — (.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _numbers(spec: str):
    nums = []
    for part in re.split(r",|\band\b", spec):
        part = part.strip()
        if "-" in part:
            a, b = (int(x) for x in part.split("-"))
            nums += [str(n) for n in range(a, b + 1)]
        elif part:
            nums.append(part)
    return nums


def _all_texts():
    for etype, r in IMMEDIATE_LEGAL_REMEDIES.items():
        for text in r["remedies"] + r["sections"]:
            yield etype, text


@pytest.mark.parametrize("etype,text", list(_all_texts()))
def test_corpus_provisions_exist(etype, text):
    for spec, act in CITE.findall(text):
        known = _sections(ACT_FILES[act])
        for n in _numbers(spec):
            assert n in known, f"{etype}: {act} s.{n} is not in the corpus ({text!r})"


def _cpc_rules() -> dict:
    out = {}
    for line in (CORPUS / "cpc_1908.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## Order (\S+) Rule (\w+) — (.*)$", line)
        if m:
            out[(m.group(1), m.group(2))] = m.group(3)
    return out


@pytest.mark.parametrize("etype,text", list(_all_texts()))
def test_cpc_orders_exist(etype, text):
    rules = _cpc_rules()
    for order, spec in ORDER_CITE.findall(text):
        for n in _numbers(spec):
            assert (order, n) in rules, f"{etype}: CPC Order {order} Rule {n} is not in the corpus ({text!r})"


@pytest.mark.parametrize("etype,text", list(_all_texts()))
def test_old_codes_only_as_earlier_references(etype, text):
    for m in re.finditer(r"\b(CrPC|IPC)\b", text):
        before = text[:m.start()]
        assert re.search(r"(earlier|before 1 July 2024)[^;()]*$", before) or "before 1 July 2024" in text, \
            f"{etype}: {m.group(1)} cited as current law in {text!r}"


def test_sections_outside_corpus_are_marked():
    for etype, r in IMMEDIATE_LEGAL_REMEDIES.items():
        for s in r["sections"]:
            if not (CITE.search(s) or ORDER_CITE.search(s)):
                assert s.endswith(NOT_IN_CORPUS), f"{etype}: {s!r} names no corpus Act and is not marked"


def test_known_titles():
    # spot checks against the corpus headings (BNSS 2023 replaced the CrPC on 1 July 2024)
    bnss = _sections("bnss_2023.md")
    assert bnss["482"] == "Direction for grant of bail to person apprehending arrest"
    assert bnss["173"] == "Information in cognizable cases"
    assert bnss["528"] == "Saving of inherent powers of High Court"
    pocso = _sections("pocso_2012.md")
    assert pocso["6"] == "Punishment for aggravated penetrative sexual assault"
    assert pocso["19"] == "Reporting of offences"
    cpc = _cpc_rules()
    assert cpc[("XXXIX", "1")] == "Cases in which temporary injunction may be granted"
    assert cpc[("XVII", "1")] == "Court may grant time and adjourn hearing"


def test_alert_renders_every_type():
    for etype in IMMEDIATE_LEGAL_REMEDIES:
        alert = build_lawyer_alert(etype, "HIGH")
        assert "APPLICABLE SECTIONS" in alert
        assert all(s in alert for s in IMMEDIATE_LEGAL_REMEDIES[etype]["sections"])
