"""Passages follow an item onto its replaced file's new version, or stay behind flagged (``citations.carry``)."""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant
from caseorg_core.review.models import Restriction, Tag

from . import carry
from .models import Anchor, AnchorCarry, AnchorTag, SourceComment
from .services import Segment, create_region_anchor, create_text_anchor
from .testing import make_source

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", "a-long-test-password")
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


def _anchor(version, user, page, text, page_text):
    start = page_text.index(text)
    return create_text_anchor(version=version, segments=[Segment(page=page, start=start, end=start + len(text))],
                              user=user)


def test_occurrences_exact_then_whitespace_insensitive():
    assert carry.occurrences("a cat and a cat", "cat") == [(2, 5), (12, 15)]
    text = "The tenant\n  paid rent."
    (start, end), = carry.occurrences(text, "tenant paid rent")
    assert text[start:end] == "tenant\n  paid rent"
    assert carry.occurrences("nothing here", "missing") == []


def test_replaced_file_moves_found_passages_and_flags_the_rest(user):
    c1 = Proceeding.objects.get(code="C1")
    p1, p2 = "Cover page", "The landlord kept the deposit. Repeat me. Repeat me."
    item, v1, _ = make_source(user, c1, "EV-7101", [(p1, "embedded"), (p2, "embedded")])
    kept = _anchor(v1, user, 2, "kept the deposit", p2)
    second = p2.index("Repeat me.", p2.index("Repeat me.") + 1)
    repeat = create_text_anchor(version=v1, segments=[Segment(page=2, start=second, end=second + 10)], user=user)
    gone = _anchor(v1, user, 1, "Cover page", p1)
    region = create_region_anchor(version=v1, page=1, rect=[0.1, 0.1, 0.5, 0.5], description="Stamp", user=user)
    unused = _anchor(v1, user, 2, "landlord", p2)
    tag = Tag.objects.create(name="deposit")
    for a in (kept, repeat, gone, region):
        SourceComment.objects.create(proceeding=c1, anchor=a, body="check", created_by=user)
    AnchorTag.objects.create(proceeding=c1, anchor=kept, tag=tag, added_by=user)

    # The new scan has an extra first page, so the text moved to page 3, with different line breaks.
    _, v2, _ = make_source(user, c1, "EV-7101", [("Fax header", "ocr"), ("New cover", "ocr"),
                                                  ("The landlord kept\nthe deposit. Repeat me. Repeat me.", "ocr")],
                           blob_seed="EV-7101-v2")
    v2.parent = v1
    v2.save(update_fields=["parent"])

    assert carry.forward(v2) == {"moved": 2, "flagged": 2}
    rows = {r.old_anchor_id: r for r in AnchorCarry.objects.filter(version=v2)}
    assert set(rows) == {kept.id, repeat.id, gone.id, region.id}  # unused passages are left alone
    assert unused.id not in rows

    moved = rows[kept.id].new_anchor
    assert (moved.version_id, moved.page_start, moved.quote) == (v2.id, 3, "kept\nthe deposit")
    assert rows[kept.id].moved == {"comments": 1, "tags": 1}
    assert AnchorTag.objects.get(tag=tag).anchor_id == moved.id
    # The second "Repeat me." is still the second one (its prefix decides).
    again = rows[repeat.id].new_anchor
    assert again.segments[0]["start"] == "The landlord kept\nthe deposit. Repeat me. Repeat me.".rindex("Repeat me.")

    assert rows[gone.id].status == AnchorCarry.Status.NOT_FOUND
    assert rows[region.id].status == AnchorCarry.Status.REGION
    assert SourceComment.objects.filter(anchor=gone).count() == 1  # stays on version 1
    # The old passages themselves never change.
    assert Anchor.objects.get(id=kept.id).version_id == v1.id

    # Running again does nothing new.
    assert carry.forward(v2) == {"moved": 0, "flagged": 0}
    info = carry.summary(c1, v2)
    assert info["moved"] == 2
    assert [(r["version"], r["status"]) for r in info["left"]] == [(1, "not_found"), (1, "region")]


def test_each_old_passage_requires_its_own_visible_version(user):
    case = Proceeding.objects.get(code="C1")
    client = APIClient()
    assert client.login(username="tester", password="a-long-test-password")
    item, old, first = make_source(user, case, "EV-7103", [("Earlier wording", "embedded")])
    _, middle, second = make_source(user, case, item.label, [("Other wording", "embedded")], "middle")
    _, new, latest = make_source(user, case, item.label, [("New wording", "embedded")], "latest")
    new.parent = middle
    new.save(update_fields=["parent"])
    for version, text in [(old, "Earlier wording"), (middle, "Other wording")]:
        anchor = _anchor(version, user, 1, text, text)
        SourceComment.objects.create(proceeding=case, anchor=anchor, body="check", created_by=user)
    assert carry.forward(new)["flagged"] == 2
    assert len(carry.summary(case, new)["left"]) == 2
    UseGrant.objects.filter(acquisition=first).update(status="revoked")
    assert [r["quote"] for r in carry.summary(case, new)["left"]] == ["Other wording"]
    Restriction.objects.create(acquisition=second, category="sealed", created_by=user)
    assert carry.summary(None, new) is None
    url = "/api/proceedings/C1/evidence"
    listed, = client.get(url).json()
    detail = client.get(f"{url}/{item.label}").json()
    assert listed["version_count"] == len(detail["versions"]) == 1
    assert listed["version"] == detail["versions"][0]
    assert listed["version"]["number"] == new.number and listed["version"]["passages"] is None
    UseGrant.objects.filter(acquisition=first).update(status="approved")
    Restriction.objects.create(acquisition=latest, category="sealed", created_by=user)
    assert carry.summary(case, new) is None


def test_passage_left_behind_gets_another_try_on_the_next_replacement(user):
    c1 = Proceeding.objects.get(code="C1")
    item, v1, _ = make_source(user, c1, "EV-7102", [("Signed by the tenant", "embedded")])
    a = _anchor(v1, user, 1, "Signed", "Signed by the tenant")
    SourceComment.objects.create(proceeding=c1, anchor=a, body="who?", created_by=user)
    _, v2, _ = make_source(user, c1, "EV-7102", [("Blurred", "ocr")], blob_seed="EV-7102-v2")
    v2.parent = v1
    v2.save(update_fields=["parent"])
    assert carry.forward(v2) == {"moved": 0, "flagged": 1}
    _, v3, _ = make_source(user, c1, "EV-7102", [("Signed by the tenant", "ocr")], blob_seed="EV-7102-v3")
    v3.parent = v2
    v3.save(update_fields=["parent"])
    assert carry.forward(v3) == {"moved": 1, "flagged": 0}
    assert SourceComment.objects.get().anchor.version_id == v3.id
