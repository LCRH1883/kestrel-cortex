"""A response refers to numbers in the filed pleading. Suggest only positions the words justify."""

import pytest

from .match_suggestions import _infer_stance, _resolve_para_ref
from .models import ParagraphAnchor
from .paragraph_words import _para_refs
from .test_match_review import review  # noqa: F401
from .tests import api_client, api_user, two_proceedings  # noqa: F401


@pytest.mark.parametrize("text", [
    "The respondent denies paragraph 4 only in part.",
    "Paragraph 4 is partly denied.",
    "Paragraph 4 is denied except as specifically admitted below.",
    "The defendant admits only the date in paragraph 4.",
    "Except for the amount, the defendant admits paragraph 4.",
    "The defendant denies part of paragraph 4.",
    "The defendant is unable to admit the allegation in paragraph 4.",
    "The respondent is not in a position to admit paragraph 4.",
    "The defendant refuses to admit paragraph 4.",
    "The defendant does not have sufficient information to deny paragraph 4.",
    "The defendant is not without knowledge of paragraph 4.",
    "It is untrue that the defendant admits paragraph 4.",
    "The letter states 'the defendant admits paragraph 4'.",
    "The defence quotes a witness who denies paragraph 4.",
    "The plaintiff says the defendant admits paragraph 4.",
    "The defendant may deny paragraph 4.",
    "If proved, paragraph 4 is admitted.",
    "The defendant would admit paragraph 4 if the receipt were produced.",
    "The defendant admits paragraph 4 but makes no admission as to paragraph 5.",
    "The defendant does not deny the allegation in paragraph 4.",
    "Does the defendant admit paragraph 4?",
    "The defendant disputes the allegation that it admits paragraph 4.",
    "The defendant is alleged to admit paragraph 4.",
    "The request to admit paragraph 4 was delivered.",
    "The plaintiff admits paragraph 4, according to a report.",
    "No one admits paragraph 4.",
    "The defendant has withdrawn its statement that it admits paragraph 4.",
    "It is unclear whether the defendant admits paragraph 4.",
    "The respondent denies paragraph 4, excluding the date.",
    "The respondent denied paragraph 4 in the previous proceeding.",
])
def test_qualified_or_reported_words_do_not_suggest_a_position(text):
    assert _infer_stance(text) is None


@pytest.mark.parametrize("text, expected", [
    ("The defendant admits paragraph 4 in part.", "partly"),
    ("Paragraph 4 is partially admitted.", "partly"),
    ("Paragraph 4 is admitted only in part.", "partly"),
    ("The defendant denies the allegations in paragraph 4.", "denies"),
    ("Paragraph 4 of the plaintiff’s claim is admitted.", "admits"),
    ("The facts in paragraph 4 are outside the defendant's knowledge.", "no_knowledge"),
    ("The respondent has no knowledge of paragraph 4.", "no_knowledge"),
    ("The defendant admits paragraph 4 in Part 1.", "admits"),
    ("The defendant denies paragraph 4 in Part 2.", "denies"),
    ("The defendant admits that the letter was delivered, as stated in paragraph 4.", "admits"),
])
def test_direct_position(text, expected):
    assert _infer_stance(text) == expected


def test_lists_obey_parts_and_subparagraph_shorthand():
    assert _para_refs("The defendant denies paragraphs [2]–[4] and [7].") == [("2-4", None), ("7", None)]
    assert _para_refs("Paragraph [4](b) is admitted.") == [("4(b)", None)]
    assert _para_refs("Paragraph (4) is admitted.") == [("4", None)]
    assert _para_refs("Paragraphs 4 (a) to (c), and 5 (a) (i) are denied.") == [
        ("4(a)-4(c)", None), ("5(a)(i)", None)]
    assert _para_refs("Part 2, paragraphs 4(a)–(c) and 5 are denied.") == [("4(a)-4(c)", "2"), ("5", "2")]
    assert _para_refs("Part 1: para. 6(b)(i), (ii) and (iii).") == [
        ("6(b)(i)", "1"), ("6(b)(ii)", "1"), ("6(b)(iii)", "1")]
    assert _para_refs("Paragraphs 2(a), (b) and (c) of Part 1.") == [
        ("2(a)", "1"), ("2(b)", "1"), ("2(c)", "1")]
    assert _para_refs("Paragraphs 1 through 3 of Part 1, and paragraph 2 of Part 2.") == [
        ("1-3", "1"), ("2", "2")]
    assert _para_refs("Paragraphs 1.2A–1.2B and 2 are denied.") == [("1.2A-1.2B", None), ("2", None)]


def test_subparagraph_keeps_its_printed_parent_after_renumbering():
    rows = [
        ParagraphAnchor(label="2", source_label="8"),
        ParagraphAnchor(label="2(a)", level=1, source_label="(c)"),
        ParagraphAnchor(label="2(a)(i)", level=2, source_label="(ii)"),
        ParagraphAnchor(label="2(b)", level=1, source_label="(d)"),
    ]
    assert _resolve_para_ref("8(c)(ii)", rows) == [rows[2]]
    assert _resolve_para_ref("8(c)-8(d)", rows) == rows[1:]
    assert _resolve_para_ref("2(a)", rows) == []


def test_ranges_require_two_endpoints_in_order_in_the_same_part():
    rows = [ParagraphAnchor(part=part, label=label) for part, label in [
        ("Part 1", "1"), ("Part 1", "1A"), ("Part 1", "2"), ("Part 2", "2"), ("Part 2", "3")]]
    for bad in ("0-2", "1-9", "1-3", "1A-3", "2-1", "2-3-4", "2-", "1-" + "9" * 5000):
        assert _resolve_para_ref(bad, rows) == []
    assert _resolve_para_ref("1-2", rows) == rows[:3]
    assert _resolve_para_ref("2-3", rows) == rows[3:]


@pytest.mark.django_db
def test_matching_uses_printed_number_after_automatic_renumbering(review):
    world, _, _, targets, source = review
    for i, p in enumerate(targets, 2):
        p.source_label = str(i)
        p.save()
    source.corrected_text = "The respondent denies paragraph 2 of Part 1."
    source.save()
    first, = world.find()
    assert first["target_paragraph_ids"] == [targets[0].pk]
    assert first["target_paragraph_labels"] == ["Part 1 ¶ 1 (printed ¶ 2)"]
    assert first["suggested_stance"] == "denies"
    source.corrected_text = "The respondent denies paragraph 1 of Part 1."
    source.save()
    assert not world.find()


@pytest.mark.django_db
def test_malformed_reference_cannot_turn_into_a_keyword_or_partial_match(review):
    world, _, _, _, source = review
    for ref in ["1-", "Part 2", "1-3", "1-2-3", "1 to", "1-" + "9" * 5000, "2XYZ", "2(a", "2 of Part 1A"]:
        source.corrected_text = "The defendant denies paragraphs " + ref + ". The parcel arrived."
        source.save()
        assert not world.find(), ref[:30]


@pytest.mark.django_db
def test_part_before_number_resolves_only_there_and_incomplete_lists_need_review(review):
    world, _, base, targets, source = review
    other = ParagraphAnchor.objects.create(family_version=base, part="Part 2", label="1", text="Costs.", created_by=world.user)
    source.corrected_text = "In Part 2, paragraph 1 is denied."
    source.save()
    only, = world.find()
    assert only["target_paragraph_ids"] == [other.pk]
    assert only["suggested_stance"] == "denies"
    source.corrected_text = "The respondent denies paragraphs 1, 2 and 9 of Part 1."
    source.save()
    rows = world.find()
    assert sorted(r["target_paragraph_ids"] for r in rows) == [[p.pk] for p in targets]
    assert all("suggested_stance" not in row and row["confidence"] == "medium" for row in rows)
    assert all("missing or ambiguous" in row["reason"] for row in rows)
