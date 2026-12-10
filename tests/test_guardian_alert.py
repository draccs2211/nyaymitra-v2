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
# "Articles 21 and 226, Constitution of India" -> corpus "## Article 21 — ..."
ART_CITE = re.compile(r"Articles? ([\d][\d ,\-and]*?),? Constitution of India\b")
# a whole Act named by its title ("Guardians and Wards Act, 1890") -> a corpus file with that 'act:' header
ACT_TITLES = {"Guardians and Wards Act, 1890": "guardians_and_wards_1890.md"}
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


def _articles() -> dict:
    out = {}
    for line in (CORPUS / "constitution_of_india.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## Article (\d+[A-Z]{0,3}) — (.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


@pytest.mark.parametrize("etype,text", list(_all_texts()))
def test_constitution_articles_exist(etype, text):
    articles = _articles()
    for spec in ART_CITE.findall(text):
        for n in _numbers(spec):
            assert n in articles, f"{etype}: Article {n} is not in the corpus ({text!r})"


def test_whole_act_titles_in_corpus():
    for title, file in ACT_TITLES.items():
        assert f"act: The {title}" in (CORPUS / file).read_text(encoding="utf-8")


@pytest.mark.parametrize("etype,text", list(_all_texts()))
def test_old_codes_only_as_earlier_references(etype, text):
    for m in re.finditer(r"\b(CrPC|IPC)\b", text):
        before = text[:m.start()]
        assert re.search(r"(earlier|before 1 July 2024)[^;()]*$", before) or "before 1 July 2024" in text, \
            f"{etype}: {m.group(1)} cited as current law in {text!r}"


def test_sections_outside_corpus_are_marked():
    for etype, r in IMMEDIATE_LEGAL_REMEDIES.items():
        for s in r["sections"]:
            if not (CITE.search(s) or ORDER_CITE.search(s) or ART_CITE.search(s) or s in ACT_TITLES):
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
    arts = _articles()
    assert arts["21"] == "Protection of life and personal liberty"
    assert arts["226"] == "Power of High Courts to issue certain writs"
    cpc = _cpc_rules()
    assert cpc[("XXXIX", "1")] == "Cases in which temporary injunction may be granted"
    assert cpc[("XVII", "1")] == "Court may grant time and adjourn hearing"


def test_alert_renders_every_type():
    for etype in IMMEDIATE_LEGAL_REMEDIES:
        alert = build_lawyer_alert(etype, "HIGH")
        assert "APPLICABLE SECTIONS" in alert
        assert all(s in alert for s in IMMEDIATE_LEGAL_REMEDIES[etype]["sections"])


# ─── Hindi alert (answers in Hindi get it in place of the English one) ──────────

from backend.agents import guardian  # noqa: E402

_DEV = re.compile(r"[\u0900-\u097F]")
_LAT = re.compile(r"[A-Za-z]")


def _nums(text: str):
    return sorted(re.findall(r"\d+[A-Z]?", text))


def test_hindi_templates_cover_every_type_line_for_line():
    assert set(guardian.IMMEDIATE_LEGAL_REMEDIES_HI) == set(IMMEDIATE_LEGAL_REMEDIES)
    for etype, en in IMMEDIATE_LEGAL_REMEDIES.items():
        hi = guardian.IMMEDIATE_LEGAL_REMEDIES_HI[etype]
        assert len(hi["remedies"]) == len(en["remedies"]), etype
        for h, e in zip(hi["remedies"], en["remedies"]):
            assert _nums(h) == _nums(e), f"{etype}: numbers differ: {h!r} vs {e!r}"
        for key in ("court", "time_sensitivity"):
            assert _nums(hi[key]) == _nums(en[key]) and _DEV.search(hi[key]), (etype, key)
    assert [_nums(h) for h in guardian.CRITICAL_SAFETY_HELPLINES_HI] == \
           [_nums(e) for e in guardian.CRITICAL_SAFETY_HELPLINES]


@pytest.mark.parametrize("etype", list(IMMEDIATE_LEGAL_REMEDIES))
def test_hindi_alert_renders_with_the_same_sections(etype):
    alert = build_lawyer_alert(etype, guardian.URGENCY_LEVELS[etype], "English screener note", language="hi")
    assert all(s in alert for s in IMMEDIATE_LEGAL_REMEDIES[etype]["sections"])   # sections unchanged
    assert "APPLICABLE SECTIONS" not in alert and "English screener note" not in alert
    rest = alert
    for s in IMMEDIATE_LEGAL_REMEDIES[etype]["sections"]:
        rest = rest.replace(s, "")
    assert len(_DEV.findall(rest)) > 3 * len(_LAT.findall(rest))        # Devanagari outside section names
    assert ("112" in alert) == (guardian.URGENCY_LEVELS[etype] == "CRITICAL")


def test_unknown_type_hindi_alert_has_no_english_note():
    alert = build_lawyer_alert("other", "HIGH", "screened as urgent", language="hi")
    assert "screened as urgent" not in alert and _DEV.search(alert) and not _LAT.search(alert)
    assert "screened as urgent" in build_lawyer_alert("other", "HIGH", "screened as urgent")


def test_english_alert_unchanged_for_other_languages():
    for lang in ("en", "hinglish", ""):
        alert = build_lawyer_alert("domestic_violence", "CRITICAL", language=lang)
        assert alert.startswith("🚨 URGENT CASE — CRITICAL PRIORITY") and "IMMEDIATE LEGAL REMEDIES:" in alert
        assert not _DEV.search(alert)


def test_verification_puts_the_hindi_alert_on_hindi_answers():
    from backend.agents.verification import verification_agent
    from tests.test_pipeline import make_state
    english = build_lawyer_alert("anticipatory_bail_urgent", "HIGH", "note")
    common = dict(final_response="उत्तर " * 100, is_emergency=True, emergency_type="anticipatory_bail_urgent",
                  urgency_level="HIGH", urgent_alert=english)

    out = verification_agent(make_state(language="hi", **common))
    hindi = build_lawyer_alert("anticipatory_bail_urgent", "HIGH", language="hi")
    assert out["urgent_alert"] == hindi and out["final_response"].startswith(hindi)
    assert "URGENT CASE" not in out["final_response"]

    for lang in ("en", "hinglish"):
        out = verification_agent(make_state(language=lang, **common))
        assert "urgent_alert" not in out and out["final_response"].startswith(english)
