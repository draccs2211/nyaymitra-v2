"""scripts/gazette_to_md.py layout rules, on synthetic word boxes (x0, y0, x1, y1, text).

Each case is a layout from the BNS 2023 Gazette that once lost or garbled a section.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import gazette_to_md as g  # noqa: E402


def w(x0, y0, x1, y1, text):
    return (x0, y0, x1, y1, text)


def texts(lines):
    return [" ".join(x[4] for x in ws) for _, ws in lines]


def test_bold_section_number_stays_on_its_line():
    # "2." sits 3.2 pt lower at the top than "In this" but shares the bottom (BNS s.2)
    words = [w(141.6, 368.7, 149.1, 377.7, "2."), w(151.6, 365.5, 159.9, 378.6, "In"),
             w(162.4, 365.5, 176.9, 378.6, "this")]
    assert texts(g.group_lines(words)) == ["2. In this"]


def test_number_offset_from_first_word_of_line():
    # "(1) Any" starts the line; "78." matches "(1)" only on the bottom (BNS s.78)
    words = [w(158.4, 125.9, 170.2, 139.1, "(1)"), w(171.9, 125.9, 189.1, 139.1, "Any"),
             w(141.6, 129.2, 154.1, 138.2, "78."), w(165.6, 141.8, 175.2, 154.9, "(i)")]
    assert texts(g.group_lines(words)) == ["78. (1) Any", "(i)"]


def test_margin_lines_not_merged():
    # margin notes: tight 9 pt spacing, first-word rule keeps them apart
    words = [w(58, 100, 90, 109, "Unlawfully"), w(58, 109.5, 90, 118.5, "taking"),
             w(58, 119, 90, 128, "coining")]
    assert texts(g.group_lines(words, any_word=False)) == ["Unlawfully", "taking", "coining"]


def _page(extra):
    # body lines from x=117 to 478 on every line, a left margin note at x=58
    body = [w(117, y, 478, y + 13, f"body{y}") for y in range(100, 700, 15)]
    return body + extra


def test_word_starting_in_margin_is_margin():
    # "person." starts in the margin and ends 0.8 pt short of the body edge (BNS s.44 title)
    page = _page([w(57.6, 400, 87.4, 410, "innocent"), w(91.0, 400, 116.2, 410, "person.")])
    body, margin = g.page_rows(page, ("L", (109, 117)))
    assert any(t == "innocent person." for _, t in margin)
    assert not any("person." in t for _, _, t in body)


def test_body_word_running_into_gutter_kept():
    # right-margin page with no clear gap: "equally" runs past the usual edge (BNS s.335)
    page = [w(58, y, 470, y + 13, f"line{y}") for y in range(100, 700, 15)]
    page += [w(439, 700, 447, 713, "be"), w(451, 700, 481, 713, "equally"),
             w(500, 300, 560, 310, "Forgery.")]
    body, margin = g.page_rows(page, ("R", (478, 486)))
    assert any("be equally" in t for _, _, t in body)
    assert [t for _, t in margin] == ["Forgery."]


def test_no_gutter_on_the_non_margin_side():
    # a short body line leaves a gap at x~478 on a left-margin page: still body, not margin
    page = _page([w(58, 400, 100, 410, "Title."), w(117, 715, 470, 728, "short"),
                  w(486, 715, 520, 728, "tail")])
    body, margin = g.page_rows(page, ("L", (109, 117)))
    assert any("short tail" in t for _, _, t in body)
    assert [t for _, t in margin] == ["Title."]


def test_citation_and_subheading_patterns():
    assert g.CITATION_TAIL.sub("", "the Navy Act, 1957 45 of 1950.") == "the Navy Act, 1957"
    assert g.CITATION_HEAD.sub("", "40 of 2019. of section 2") == "of section 2"
    assert g.SUBHEAD.match("Of right of private defence")
    assert g.SUBHEAD.match("of abetment")
    assert not g.SUBHEAD.match("of any person,")           # continuation line, ends with a comma
    assert not g.SUBHEAD.match("Of theft.")
