"""Passages after a document is read again: followed when certain, listed for a person otherwise (``citations.recheck``)."""

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceFlag, UseGrant
from caseorg_core.extraction.models import ExtractionRun

from . import carry, ocr_review, recheck, review_state
from .models import Anchor, AnchorCarry, SourceComment
from .services import Segment, create_region_anchor, create_text_anchor
from .test_ocr_citation_review import _add_generation, _make_rendition, _review_url
from .testing import grant, make_source

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", "a-long-test-password")
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


@pytest.fixture
def c1(user):
    return Proceeding.objects.get(code="C1")


def _noted(user, case, version, page, text, quote, *, at=None):
    """A passage with a comment on it."""
    start = text.index(quote) if at is None else at
    anchor = create_text_anchor(version=version, segments=[Segment(page=page, start=start, end=start + len(quote))],
                                user=user)
    return anchor, SourceComment.objects.create(proceeding=case, anchor=anchor, body="note", created_by=user)


def _items(client, case, item, version):
    data = client.get(_review_url(case.code, item.label, version.number)).json()
    return {row["anchor_id"]: row for row in data["items"]}


def test_certain_passages_follow_and_doubtful_ones_wait(user, client, c1):
    p1 = "The tenant paid the deposit. Signed twice. Signed twice."
    p2 = "Invoice 1,000 is due. 임차인은 계약서를 받았다."
    p3 = "Rent for May. Page three text."
    item, version, _ = make_source(user, c1, "EV-8201", [(p1, "ocr"), (p2, "ocr"), (p3, "ocr")])
    sure, sure_note = _noted(user, c1, version, 1, p1, "paid the deposit")
    twice, twice_note = _noted(user, c1, version, 1, p1, "Signed twice")
    amount, amount_note = _noted(user, c1, version, 2, p2, "Invoice 1,000")
    korean, korean_note = _noted(user, c1, version, 2, p2, "계약서를 받았다")
    other_page, other_note = _noted(user, c1, version, 3, p3, "Rent for May")
    flag = EvidenceFlag.objects.create(proceeding=c1, evidence_item=item, anchor=sure, importance="critical")

    # New OCR: a heading was added, one misread amount, and a line now read only on another page.
    run2 = _add_generation(version, [
        ("HEADING\n" + p1.replace("paid the", "paid\nthe") + " Rent for May.", "ocr"),
        ("Invoice 1,000,000 is due. 임차인은   계약서를 받았다.", "ocr"), ("Rcnt for Nay. Page three text.", "ocr")])
    assert recheck.run(version.pk, run2.pk) == {"followed": 2, "to_check": 3}

    for note in (sure_note, twice_note, amount_note, korean_note, other_note, flag):
        note.refresh_from_db()
    assert sure_note.anchor.run_id == korean_note.anchor.run_id == run2.pk
    assert flag.anchor_id == sure_note.anchor_id != sure.pk
    assert (sure_note.anchor.quote, korean_note.anchor.quote) == ("paid\nthe deposit", "계약서를 받았다")
    assert [n.anchor_id for n in (twice_note, amount_note, other_note)] == [twice.pk, amount.pk, other_page.pk]
    log = AuditEvent.objects.filter(action=actions.CITATION_FOLLOWED).order_by("id")
    assert [(e.target_id, e.actor_label, e.detail["new_anchor_id"]) for e in log] == [
        (str(sure.pk), "System", sure_note.anchor_id), (str(korean.pk), "System", korean_note.anchor_id)]

    rows = _items(client, c1, item, version)
    assert {pk: r["status"] for pk, r in rows.items()} == {
        twice.pk: "several_matches", amount.pk: "text_changed", other_page.pk: "found_elsewhere"}
    assert len(rows[twice.pk]["candidates"]) == 2 and rows[twice.pk]["suggested_segments"] is None
    assert rows[amount.pk]["candidates"][0]["near"] is True
    assert rows[amount.pk]["candidates"][0]["marks"][0]["rects"]
    assert rows[other_page.pk]["candidates"][0]["segments"][0]["page"] == 1

    # A waiting passage opens as it was cited, and says so. A followed one has nothing to say.
    detail = client.get(f"/api/proceedings/C1/anchors/{twice.pk}").json()
    assert (detail["quote"], detail["alignment"]["status"]) == ("Signed twice", "resolved")
    assert detail["run"]["generation"] == 1
    assert detail["review"] == {"why": "new_reading", "version": version.number}
    assert client.get(f"/api/proceedings/C1/anchors/{sure_note.anchor_id}").json()["review"] is None
    assert review_state.item_flags(c1, [item])[item.pk][0]["label"].startswith("3 passages to check")

    # Repeating the job changes nothing, and a superseded reading is left alone.
    anchors = Anchor.objects.count()
    assert recheck.run(version.pk, run2.pk) == {"followed": 0, "to_check": 3}
    assert Anchor.objects.count() == anchors and log.count() == 2
    assert "skipped" in recheck.run(version.pk, sure.run_id)

    # The person accepts one proposed place, and keeps the others.
    url = _review_url("C1", item.label, version.number)
    assert client.post(f"{url}/{twice.pk}", {"action": "reanchor", "run_id": run2.pk}, format="json").status_code == 400
    done = client.post(f"{url}/{twice.pk}", {"action": "reanchor", "run_id": run2.pk,
                                             "segments": rows[twice.pk]["candidates"][1]["segments"]}, format="json")
    assert done.status_code == 200, done.content
    for pk in (amount.pk, other_page.pk):
        assert client.post(f"{url}/{pk}", {"action": "keep_original", "run_id": run2.pk},
                           format="json").status_code == 200
    assert review_state.item_flags(c1, [item]) == {}
    assert client.get(f"/api/proceedings/C1/anchors/{amount.pk}").json()["review"] is None


def test_a_single_match_is_doubtful_when_the_old_page_had_two(user, c1):
    old = "Paid 5 May. Later: paid. Paid 5 May."
    _, version, _ = make_source(user, c1, "EV-8202", [(old, "ocr")])
    first, note = _noted(user, c1, version, 1, old, "Paid 5 May")
    run2 = _add_generation(version, [("Paid S Nay. Later: paid. Paid 5 May.", "ocr")])  # the first one was misread
    assert recheck.run(version.pk, run2.pk) == {"followed": 0, "to_check": 1}
    note.refresh_from_db()
    assert note.anchor_id == first.pk


def test_identical_page_follows_even_when_words_repeat(user, c1):
    text = "Agreed. Agreed. 동의함. 동의함."
    _, version, _ = make_source(user, c1, "EV-8203", [(text, "ocr"), ("Other", "ocr")])
    _, note = _noted(user, c1, version, 1, text, "동의함", at=text.rindex("동의함"))
    run2 = _add_generation(version, [(text, "ocr"), ("Other words now", "ocr")])
    assert recheck.run(version.pk, run2.pk)["followed"] == 1
    note.refresh_from_db()
    assert note.anchor.run_id == run2.pk and note.anchor.segments[0]["start"] == text.rindex("동의함")


def test_batches_go_on_by_themselves(user, c1, monkeypatch, django_capture_on_commit_callbacks):
    words = ["alpha", "bravo", "charlie", "delta", "echo"]
    text = " ".join(words)
    _, version, _ = make_source(user, c1, "EV-8204", [(text, "ocr")])
    for w in words:
        _noted(user, c1, version, 1, text, w)
    queued = []
    monkeypatch.setattr(recheck, "BATCH", 2)
    monkeypatch.setattr(recheck, "async_task", lambda task, *args, **kwargs: queued.append(args))
    with django_capture_on_commit_callbacks(execute=True):
        run2 = _add_generation(version, [("New line. " + text, "ocr")])
    assert queued == [(version.pk, run2.pk, 0, "readings")]  # saving the finished reading queued it
    followed = 0
    while queued:
        with django_capture_on_commit_callbacks(execute=True):
            followed += recheck.run(*queued.pop(0))["followed"]
    assert followed == 5
    assert not SourceComment.objects.filter(anchor__version=version).exclude(anchor__run=run2).exists()


def test_each_case_is_followed_only_where_it_may_see_the_file(user, c1):
    text = "One shared quote."
    item, version, _ = make_source(user, c1, "EV-8205", [(text, "ocr")])
    other = Proceeding.objects.create(code="RCK2", label="Second", is_synthetic=True)
    copy = grant(user, other, item, version.blob)
    anchor, note = _noted(user, c1, version, 1, text, "shared quote")
    theirs = SourceComment.objects.create(proceeding=other, anchor=anchor, body="theirs", created_by=user)
    UseGrant.objects.filter(acquisition=copy).update(status=UseGrant.Status.REVOKED)
    run2 = _add_generation(version, [("New. " + text, "ocr")])
    assert recheck.run(version.pk, run2.pk)["followed"] == 1
    note.refresh_from_db()
    theirs.refresh_from_db()
    assert note.anchor.run_id == run2.pk and theirs.anchor_id == anchor.pk


def test_frozen_binder_keeps_its_exact_passage(user, client, c1):
    if not apps.is_installed("caseorg_legal.binders"):
        pytest.skip("Requires binders")
    text = "The buyer paid 100 dollars. 매수인은 대금을 지급하였다."
    item, version, _ = make_source(user, c1, "EV-8206", [(text, "ocr")])
    both, note = _noted(user, c1, version, 1, text, "paid 100 dollars")
    start = text.index("대금을")
    frozen_only = create_text_anchor(version=version, segments=[Segment(page=1, start=start, end=start + 3)], user=user)
    models = {n: apps.get_model("binders", n) for n in ("Binder", "BinderEdition", "BinderLeaf", "BinderPlacement")}
    binder = models["Binder"].objects.create(proceeding=c1, title="Record", created_by=user)
    edition = models["BinderEdition"].objects.create(binder=binder, number=1, status="draft")
    leaf = models["BinderLeaf"].objects.create(edition=edition, volume=1, leaf=1, kind="source", version=version,
                                               source_page=1)
    placed = [models["BinderPlacement"].objects.create(edition=edition, leaf=leaf, anchor=a, version=version,
                                                       page_start=1, page_end=1) for a in (both, frozen_only)]
    edition.status, edition.frozen_at, edition.frozen_by = "frozen", timezone.now(), user
    edition.manifest, edition.manifest_sha256 = {"leaves": 1}, "f" * 64
    edition.save()

    run2 = _add_generation(version, [("Cover. " + text, "ocr")])
    assert recheck.run(version.pk, run2.pk)["followed"] == 2
    note.refresh_from_db()
    assert note.anchor.run_id == run2.pk  # the working note followed; the frozen edition did not
    for placement, anchor in zip(placed, (both, frozen_only)):
        placement.refresh_from_db()
        assert (placement.anchor_id, placement.version_id) == (anchor.pk, version.pk)
        assert placement.anchor.run.generation == 1
    assert not _items(client, c1, item, version)

    # Replacing the file moves nothing the edition cites either.
    _, v2, _ = make_source(user, c1, "EV-8206", [("Better scan. " + text, "ocr")], blob_seed="EV-8206-v2")
    v2.parent = version
    v2.save(update_fields=["parent"])
    carry.forward(v2)
    for placement, anchor in zip(placed, (both, frozen_only)):
        placement.refresh_from_db()
        assert (placement.anchor_id, placement.version_id) == (anchor.pk, version.pk)


def test_filed_pleading_paragraph_keeps_its_passage(user, c1):
    if not apps.is_installed("caseorg_legal.register"):
        pytest.skip("Requires the court document register")
    paragraph = apps.get_model("register", "ParagraphAnchor")
    names = {q.model for q in (fn(c1) for fn in ocr_review.review_usage._MUTABLE.values())}
    assert paragraph not in names
    assert apps.get_model("binders", "BinderPlacement") not in names
    assert not {m for m in names if m._meta.app_label in ("production", "register", "binders")}


def test_replaced_file_leaves_doubtful_passages_for_a_person_who_can_settle_them(user, client, c1):
    text = "Signed on 5 May. 서명함. 서명함."
    item, v1, _ = make_source(user, c1, "EV-8207", [(text, "embedded")])
    date, date_note = _noted(user, c1, v1, 1, text, "5 May")
    twice, twice_note = _noted(user, c1, v1, 1, text, "서명함")
    area = create_region_anchor(version=v1, page=1, rect=[0.1, 0.1, 0.4, 0.4], description="Stamp", user=user)
    area_note = SourceComment.objects.create(proceeding=c1, anchor=area, body="stamp", created_by=user)
    _, v2, _ = make_source(user, c1, "EV-8207", [("Signed on 6 May. 서명함. 서명함.", "ocr")], blob_seed="EV-8207-v2")
    v2.parent = v1
    v2.save(update_fields=["parent"])
    assert carry.forward(v2) == {"moved": 0, "flagged": 3}
    run = v2.extraction_runs.get()

    rows = _items(client, c1, item, v2)
    assert {pk: (r["status"], r["old_version"]) for pk, r in rows.items()} == {
        date.pk: ("text_changed", 1), twice.pk: ("several_matches", 1), area.pk: ("region_or_non_text", 1)}
    assert client.get(f"/api/proceedings/C1/anchors/{date.pk}").json()["review"] == {"why": "new_version", "version": 2}
    assert "3 passages" in review_state.item_flags(c1, [item])[item.pk][0]["label"]

    url = _review_url("C1", item.label, 2)
    picked = client.post(f"{url}/{date.pk}", {"action": "reanchor", "run_id": run.pk,
                                              "segments": rows[date.pk]["candidates"][0]["segments"]}, format="json")
    assert picked.status_code == 200, picked.content
    assert client.post(f"{url}/{twice.pk}", {"action": "keep_original", "run_id": run.pk}, format="json").status_code == 200
    assert client.post(f"{url}/{area.pk}", {"action": "reanchor", "run_id": run.pk}, format="json").status_code == 200
    for note in (date_note, twice_note, area_note):
        note.refresh_from_db()
    assert date_note.anchor.version_id == area_note.anchor.version_id == v2.pk
    assert twice_note.anchor_id == twice.pk
    assert carry.summary(c1, v2) is None  # nothing left to list under the item's versions
    # Reading version 2 again does not ask about the kept passage of version 1 a second time.
    _add_generation(v2, [("Signed on 6 May. 서명함. 서명함!", "ocr")])
    assert twice.pk not in _items(client, c1, item, v2)


def test_evidence_link_takes_the_new_files_copy(user, client, c1):
    if not apps.is_installed("caseorg_legal.arguments"):
        pytest.skip("Requires evidence links")
    from caseorg_core.cases.models import ClaimIssue

    text = "Balance 900 owed."
    item, v1, first = make_source(user, c1, "EV-8208", [(text, "embedded")])
    start = text.index("900")
    anchor = create_text_anchor(version=v1, segments=[Segment(page=1, start=start, end=start + 3)], user=user)
    use = apps.get_model("arguments", "EvidenceUse").objects.create(
        proceeding=c1, claim=ClaimIssue.objects.create(proceeding=c1, local_id="CL-R", title="Debt"),
        evidence_item=item, acquisition=first, anchor=anchor, direction="supports", author=user)
    _, v2, second = make_source(user, c1, "EV-8208", [("Balance 9OO owed.", "ocr")], blob_seed="EV-8208-v2")
    v2.parent = v1
    v2.save(update_fields=["parent"])
    carry.forward(v2)
    row = _items(client, c1, item, v2)[anchor.pk]
    assert row["candidates"][0]["text"] == "9OO"
    done = client.post(f"{_review_url('C1', item.label, 2)}/{anchor.pk}", {
        "action": "reanchor", "run_id": v2.extraction_runs.get().pk, "segments": row["candidates"][0]["segments"],
    }, format="json")
    assert done.status_code == 200, done.content
    use.refresh_from_db()
    assert (use.anchor.version_id, use.acquisition_id) == (v2.pk, second.pk)


def test_replacement_leaves_notes_of_a_case_without_the_new_file(user, c1):
    text = "One shared quote."
    item, v1, _ = make_source(user, c1, "EV-8209", [(text, "ocr")])
    other = Proceeding.objects.create(code="RCK3", label="Third", is_synthetic=True)
    grant(user, other, item, v1.blob)
    anchor, note = _noted(user, c1, v1, 1, text, "shared quote")
    theirs = SourceComment.objects.create(proceeding=other, anchor=anchor, body="theirs", created_by=user)
    _, v2, _ = make_source(user, c1, "EV-8209", [("New. " + text, "ocr")], blob_seed="EV-8209-v2")
    v2.parent = v1
    v2.save(update_fields=["parent"])
    assert carry.forward(v2) == {"moved": 1, "flagged": 0}
    note.refresh_from_db()
    theirs.refresh_from_db()
    assert note.anchor.version_id == v2.pk and theirs.anchor_id == anchor.pk
    assert AnchorCarry.objects.get().moved == {"comments": 1}


def test_area_of_a_page_waits_when_the_reading_copy_changes(user, client, c1):
    item, version, _ = make_source(user, c1, "EV-8210", [("Text", "ocr")])
    area = create_region_anchor(version=version, page=1, rect=[0.1, 0.1, 0.4, 0.4], description="인장", user=user)
    SourceComment.objects.create(proceeding=c1, anchor=area, body="seal", created_by=user)
    run2 = _add_generation(version, [("Text", "ocr")], rendition=_make_rendition(version, "ev-8210"))
    assert run2.status == ExtractionRun.Status.READY
    assert recheck.run(version.pk, run2.pk) == {"followed": 0, "to_check": 1}
    row = _items(client, c1, item, version)[area.pk]
    assert row["same_area"] is True and row["old_marks"][0]["rects"] == [[0.1, 0.1, 0.4, 0.4]]


def test_review_identity_requires_the_same_passage_and_offsets_even_with_equal_words(user, c1):
    from .anchor_match import same_passage

    text = "Agreed. Agreed. 동의함. 동의함."
    _, version, _ = make_source(user, c1, "EV-8269", [(text, "ocr")])
    original, _ = _noted(user, c1, version, 1, text, "동의함", at=text.rindex("동의함"))
    _add_generation(version, [(text, "ocr")])
    right, _ = _noted(user, c1, version, 1, text, "동의함", at=text.rindex("동의함"))
    wrong, _ = _noted(user, c1, version, 1, text, "동의함")
    assert same_passage(original, right)
    assert not same_passage(right, original)
    assert not same_passage(original, wrong)
    other = "Header. 동의함."
    _add_generation(version, [(other, "ocr")])
    partial, _ = _noted(user, c1, version, 1, other, "동의함")
    assert not same_passage(original, partial)
    moved = "Further notes. Header. 동의함."
    _add_generation(version, [(moved, "ocr")])
    later, _ = _noted(user, c1, version, 1, moved, "동의함")
    assert same_passage(partial, later)
    _, second, _ = make_source(user, c1, "EV-8270", [(moved, "ocr")])
    unrelated, _ = _noted(user, c1, second, 1, moved, "동의함")
    assert not same_passage(partial, unrelated)
