"""Visible cells, original document paths and logical row and column positions in saved web pages."""

import pytest

from .html import blocks_of, parse


def blocks(fragment):
    return blocks_of(parse("<html><body>" + fragment + "</body></html>"))


@pytest.mark.parametrize("attribute", [
    "hidden", "hidden='until-found'", 'style="display:\n none !important;"',
    'style="color:red; VISIBILITY :\tHidden"', 'style="visibility:collapse;"',
    'style="display: /**/ none;"', 'style="display:none !important; display:block;"',
    'style="display:none /* unfinished"', 'style="display:none; /* display:block;"',
])
def test_invisible_words_do_not_leave_a_heading_or_change_the_date(attribute):
    sections = blocks(f"<h2 {attribute}>Private</h2><p>입금 <span {attribute}>6 April</span>3 March</p>")
    assert [(s.key, s.text, s.heading_path) for s in sections] == [("/html/body/p", "입금 3 March", [])]


def test_similar_or_overridden_css_is_not_the_hidden_property():
    sections = blocks('<p style="--display:none">A</p><p style="display:none; display:block">B</p>'
                      '<p style="display:noneSuch">C</p><p style="visibility:hidden;visibility:visible">D</p>')
    assert [s.text for s in sections] == ["A", "B", "C", "D"]


def test_mixed_cell_types_and_spans_preserve_paths_and_leave_gaps():
    sections = blocks(
        '<table><tr><th colspan="2">Notes</th><th>Date</th></tr>'
        '<tr><td><p>수리</p></td><td></td><th rowspan="2">3 March 2025</th></tr>'
        '<tr><th>완료</th><td hidden>Private</td><td>Done</td></tr></table>')
    assert [(s.key.split("/table/")[1], s.text, s.geometry["html_cell"]) for s in sections] == [
        ("tr[1]/th[1]", "Notes", [1, 1, 1, 1]),
        ("tr[1]/th[2]", "Date", [1, 1, 3, 1]),
        ("tr[2]/td[1]", "수리", [1, 2, 1, 2]),
        ("tr[2]/th", "3 March 2025", [1, 2, 3, 3]),
        ("tr[3]/th", "완료", [1, 3, 1, 3]),
        ("tr[3]/td[2]", "Done", [1, 3, 4, 3]),
    ]


def test_rowspan_zero_stops_at_its_own_group_and_quoted_cells_stay_quotes():
    sections = blocks('<table><tbody><tr><td rowspan="0">Date</td><td>First</td></tr>'
                      '<tr><td>Last</td></tr></tbody><tbody><tr><td>Next</td></tr></tbody></table>'
                      '<blockquote><table><tr><td>Old</td></tr></table></blockquote>')
    assert [s.geometry["html_cell"] for s in sections[:-1]] == [
        [1, 1, 1, 2], [1, 1, 2, 1], [1, 2, 2, 2], [1, 3, 1, 3]]
    assert sections[-1].text == "Old" and sections[-1].type == "quote"
    assert not sections[-1].geometry


@pytest.mark.parametrize("span", ["0", "-2", "999999999999", "two", "900"])
def test_unreadable_span_keeps_the_text_but_disables_date_inference_for_this_table(span):
    sections = blocks(f'<table><tr><td>Date</td><td colspan="{span}">Note</td></tr></table>'
                      '<table><tr><td>Next</td></tr></table>')
    assert [(s.text, s.geometry["html_cell"]) for s in sections] == [
        ("Date", None), ("Note", None), ("Next", [2, 1, 1, 1])]


def test_nested_tables_and_quotes_do_not_blend_into_parent_text():
    sections = blocks('<table><tr><td>Before<table><tr><td>Inside</td></tr></table>After</td>'
                      '<td><blockquote>Quoted</blockquote></td></tr></table>')
    assert [s.text for s in sections] == ["Before", "Inside", "After", "Quoted"]
    assert sections[1].geometry["html_cell"] == [2, 1, 1, 1]
    assert sections[-1].type == "quote"
    assert sections[0].geometry["html_cell"] is sections[2].geometry["html_cell"] is None


@pytest.mark.parametrize("attr", ["hidden", "style='display:none'", "style='visibility:hidden'", "style='mso-hide:all'"])
def test_hidden_markup_and_image_links_are_removed_from_both_previews(attr):
    from caseorg_core.correspondence.services import render

    from .html import sanitize

    fragment = f'<p>Prefix <span {attr}>Hiddenword<img src="cid:secret"></span>Tail.</p>'
    inline = []
    email = render.sanitize(fragment, inline.append)
    webpage, _ = sanitize(parse(fragment))
    assert not inline
    for result in (email, webpage):
        assert "Hiddenword" not in result
        assert "Prefix " in result and "Tail." in result


def test_body_and_unknown_container_visibility_survive_markup_normalisation():
    from caseorg_core.correspondence.parsers.html_text import html_to_text
    from caseorg_core.correspondence.services import render

    from .html import sanitize

    for fragment in ('<html><body hidden>Hiddenword</body></html>', '<aside hidden>Hiddenword</aside>Visible',
                     '<section style="visibility:collapse">Hiddenword</section>Visible'):
        assert "Hiddenword" not in html_to_text(fragment)
        assert "Hiddenword" not in render.sanitize(fragment, lambda cid: None)
        assert "Hiddenword" not in sanitize(parse(fragment))[0]


def test_unicode_xhtml_mail_retains_visible_text_when_the_prolog_declares_an_encoding():
    from caseorg_core.correspondence.parsers.html_text import html_to_text
    from caseorg_core.correspondence.services import render

    fragment = ('<?xml version="1.0" encoding="UTF-8"?><html><body>'
                '<span hidden>Private</span><p>내역 확인</p></body></html>')
    assert html_to_text(fragment).strip() == "내역 확인"
    assert render.sanitize(fragment, lambda cid: None) == "<p>내역 확인</p>"
    assert [s.text for s in blocks_of(parse(fragment))] == ["내역 확인"]
