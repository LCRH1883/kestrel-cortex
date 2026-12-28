"""An amended pleading's marks in use: hand strike-outs, left-out rows, and the comparison that follows them."""

import pytest
from django.db import connection

from caseorg_core.cases.models import ClaimIssue

from .models import ParagraphAnchor
from .test_amendment_follow import _row, pleading  # noqa: F401
from .tests import api_client, api_user, two_proceedings  # noqa: F401

pytestmark = pytest.mark.django_db


def _url(pleading, version, paragraph=None):
    base = f"/api/proceedings/{pleading.case.code}/documents/{pleading.family.id}/versions/{version.id}/paragraphs"
    return f"{base}/{paragraph.id}" if paragraph else base


def _struck(row):
    return [row["text"][a:b] for a, b in (row["marks"] or {}).get("struck", [])]


def test_text_is_struck_out_by_hand_and_the_strike_taken_off(pleading, api_client):  # noqa: F811
    p = pleading.new["3"]  # "The plaintiff delivered the pallets on April 2, 2024."
    start = p.text.index("on April")
    res = api_client.patch(_url(pleading, pleading.v2, p), {"strike": {"start": start, "end": len(p.text) - 1}}, format="json")
    assert res.status_code == 200, res.content
    row = next(r for r in res.json()["paragraphs"] if r["id"] == p.id)
    assert _struck(row) == ["on April 2, 2024"] and row["marks"]["manual"] is True
    p.refresh_from_db()
    assert p.text.endswith("on April 2, 2024."), "the printed text is kept"
    assert p.effective_text == "The plaintiff delivered the pallets ."

    # Part of the strike-out comes off again.
    res = api_client.patch(
        _url(pleading, pleading.v2, p), {"strike": {"start": start, "end": start + len("on April"), "struck": False}},
        format="json")
    assert _struck(next(r for r in res.json()["paragraphs"] if r["id"] == p.id)) == [" 2, 2024"]

    # Splitting keeps a hand strike-out with its words.
    cut = p.text.index("the pallets")
    res = api_client.post(f"{_url(pleading, pleading.v2, p)}/split", {"offsets": [cut]}, format="json")
    assert res.status_code == 201, res.content
    pieces = [r for r in res.json()["paragraphs"] if "2, 2024" in r["text"]]
    assert len(pieces) == 1 and _struck(pieces[0]) == [" 2, 2024"]

    # Back to the PDF's marks: this version has no file, so none.
    res = api_client.patch(_url(pleading, pleading.v2, ParagraphAnchor.objects.get(id=pieces[0]["id"])), {"marks": None}, format="json")
    assert next(r for r in res.json()["paragraphs"] if r["id"] == pieces[0]["id"])["marks"] is None
    assert api_client.patch(_url(pleading, pleading.v2, p), {"strike": {"start": 5, "end": 5}}, format="json").status_code == 400


def test_database_includes_paragraphs_by_default_for_older_writers(pleading):  # noqa: F811
    paragraph = pleading.new["1"]
    with connection.cursor() as cursor:
        cursor.execute("UPDATE register_paragraphanchor SET left_out = DEFAULT WHERE id = %s", [paragraph.pk])
    paragraph.refresh_from_db()
    assert paragraph.left_out is False


def test_a_left_out_row_is_kept_but_not_compared_or_counted(pleading, api_client):  # noqa: F811
    title_page = pleading.new["1"]
    res = api_client.patch(_url(pleading, pleading.v2, title_page), {"left_out": True}, format="json")
    assert res.status_code == 200, res.content
    row = next(r for r in res.json()["paragraphs"] if r["id"] == title_page.id)
    assert row["left_out"] is True and row["counted"] is False
    assert len(res.json()["paragraphs"]) == len(pleading.new), "the row stays in the list"

    body = pleading.compare(api_client)
    assert title_page.id not in {m["new_paragraph_id"] for m in body["mappings"]}
    first = next(m for m in body["mappings"] if m["old_paragraph_id"] == pleading.old["1"].id)
    assert first["kind"] == "removed", "its old counterpart has nothing to match in the new version"

    res = api_client.patch(_url(pleading, pleading.v2, title_page), {"left_out": False}, format="json")
    assert next(r for r in res.json()["paragraphs"] if r["id"] == title_page.id)["left_out"] is False


def test_the_pdfs_marks_decide_what_was_amended_and_what_was_struck(pleading, api_client):  # noqa: F811
    # The amended PDF prints old ¶5 with one word struck and one underlined, under the same number...
    five = pleading.new["5"]
    five.text = "The defendant told the plaintiff by telephone email that the tiles were cracked."
    at = five.text.index("telephone")
    five.marks = {"struck": [[at, at + 9]], "underlined": [[at + 10, at + 15]]}
    five.save()
    # ...old ¶7 renumbered 6, the old number struck out beside the new one, with words added...
    six = pleading.new["6"]
    six.text = pleading.old["7"].text + " The defendant has not paid it."
    six.marks = {"struck": [], "underlined": [[len(pleading.old["7"].text) + 1, len(six.text)]], "old_label": "7", "label_added": True}
    six.save()
    # ...and old ¶6 still printed, struck out whole, after new ¶5.
    gone = f"6. {pleading.old['6'].text}"
    five.text = f"{five.text}\n{gone}"
    five.marks = {**five.marks, "struck": [*five.marks["struck"], [len(five.text) - len(gone), len(five.text)]]}
    five.save()

    body = pleading.compare(api_client)
    by_old = {m["old_paragraph"]["label"]: m for m in body["mappings"] if m["old_paragraph"]}
    assert (by_old["5"]["kind"], by_old["5"]["new_paragraph"]["label"], by_old["5"]["carry_links"]) == ("changed", "5", True)
    assert (by_old["7"]["kind"], by_old["7"]["new_paragraph"]["label"], by_old["7"]["carry_links"]) == ("changed", "6", True)
    assert "old number 7 struck out" in by_old["7"]["summary"]
    assert by_old["6"]["kind"] == "removed" and by_old["6"]["struck_in_pdf"] is True
    assert by_old["6"]["similar_new"] == [], "struck-out words do not count as still pleaded"

    rows = [_row(m) for m in body["mappings"]]
    for row in rows:
        if row["old_paragraph_id"] == pleading.old["6"].id:
            row["removed_disposition"] = "strike_orphaned_claims"
    assert pleading.confirm(api_client, rows).status_code == 200
    struck = ClaimIssue.objects.get(pk=pleading.claims["6"].pk)
    assert struck.status == "struck" and struck.get_status_display() == "Struck out"
    assert pleading.new["6"].claim_links.filter(claim=pleading.claims["7"]).exists(), "the amended paragraph keeps its allegation"
    assert pleading.new["5"].claim_links.filter(claim=pleading.claims["5"]).exists()

    # The struck claim can still be opened and referred to.
    brief = api_client.get(f"/api/proceedings/{pleading.case.code}/claims/A6/brief")
    assert brief.status_code == 200 and brief.json()["status"] == "struck"

    # Undoing the comparison gives the claim its status back.
    undone = pleading.undo(api_client)
    assert undone.status_code == 200, undone.content
    struck.refresh_from_db()
    assert struck.status == "open"
