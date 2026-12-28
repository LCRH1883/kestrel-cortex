"""One answer to "is this evidence in the other case too?", for the panel, sending and the link picker."""

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.documents import fixtures, shared_items, transfer, trash
from caseorg_core.documents.models import DocumentVersion, EvidenceItem, LabelAlias, UseGrant
from caseorg_core.documents.tests import client, upload  # noqa: F401 - fixtures
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import Restriction

pytestmark = pytest.mark.django_db(transaction=True)

PAGE = [("Balcony report", "embedded")]


@pytest.fixture
def user(client):  # noqa: F811
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def c1(user):
    return Proceeding.objects.get(code="C1")


@pytest.fixture
def c3(user):
    return Proceeding.objects.get(code="C3")


def make(user, case, label, seed):
    return make_source(user, case, label, PAGE, blob_seed=seed)[0]


def found(case, item, other):
    return [(m.item.pk, m.basis) for m in shared_items.in_case(case, item, other)]


def withdraw(case, item, sha=None):
    grants = UseGrant.objects.filter(proceeding=case, acquisition__evidence_item=item)
    if sha:
        grants = grants.filter(acquisition__blob__sha256=sha)
    assert grants.update(status=UseGrant.Status.REVOKED)


def seal(case, item):
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, basis="Order", created_by=item.created_by)


def bin_it(case, item):
    trash.trash(case, item, reason="", user=item.created_by)


def send(case, other, item, user):
    return transfer.send_to_case(case, other, [item.label], user=user)


def test_shared_record_is_found_from_both_sides(user, c1, c3):
    item, version, _ = make_source(user, c1, "EV-8001", PAGE)
    assert found(c1, item, c3) == []
    grant(user, c3, item, version.blob)
    assert found(c1, item, c3) == found(c3, item, c1) == [(item.pk, "shared")]


def test_recorded_copy_is_named_by_direction_and_survives_renumbering_and_a_new_file(user, c1, c3):
    item = make(user, c1, "EV-8001", "a")
    copy = transfer.copy_item_to_case(source_proceeding=c1, target_proceeding=c3, item=item, user=user).target
    EvidenceItem.objects.filter(pk=item.pk).update(label="EV-8055")
    LabelAlias.objects.create(proceeding=c1, label="EV-8001", evidence_item=item)
    item.refresh_from_db()
    # Another file of C1 has the number the copy has in C3: numbers alone never match.
    if not EvidenceItem.objects.filter(proceeding=c1, label=copy.label).exists():
        make(user, c1, copy.label, "unrelated")
    assert found(c1, item, c3) == [(copy.pk, "copy_sent")]
    assert found(c3, copy, c1) == [(item.pk, "copy_received")]
    assert shared_items.basis_label("copy_sent", c3) == "Copy sent to C3"
    assert shared_items.basis_label("copy_received", c1) == "Copy received from C1"
    (match,) = shared_items.in_case(c1, item, c3)
    assert (match.has_newest, match.other_version) == (True, False)

    make(user, c1, "EV-8055", "a, corrected")
    (match,) = shared_items.in_case(c1, item, c3)
    assert (match.basis, match.has_newest, match.other_version) == ("copy_sent", False, True)


def test_file_both_cases_received_separately_is_the_same_file(user, c1, c3):
    item, own = make(user, c1, "EV-8001", "same"), make(user, c3, "EV-8777", "same")
    make(user, c3, "EV-8001", "another file, same number and title")
    assert found(c1, item, c3) == [(own.pk, "same_file")]
    assert found(c3, own, c1) == [(item.pk, "same_file")]
    # A letter or court document with the same bytes is another kind of record, with its own numbers.
    EvidenceItem.objects.filter(pk=own.pk).update(area="correspondence")
    assert found(c1, item, c3) == []


def test_empty_files_are_not_the_same_file(user, c1, c3):
    item, own = make(user, c1, "EV-8001", "same"), make(user, c3, "EV-8777", "same")
    type(item.versions.get().blob).objects.filter(versions__evidence_item__in=[item, own]).update(size=0)
    assert found(c1, item, c3) == []


def test_every_match_is_listed_best_reason_first(user, c1, c3):
    item = make(user, c1, "EV-8001", "same")
    own = make(user, c3, "EV-8777", "same")
    copy = transfer.copy_item_to_case(source_proceeding=c1, target_proceeding=c3, item=item, user=user).target
    assert found(c1, item, c3) == [(copy.pk, "copy_sent"), (own.pk, "same_file")]


@pytest.mark.parametrize("hide", [seal, withdraw, bin_it], ids=["sealed", "withdrawn", "trashed"])
@pytest.mark.parametrize("separately", [False, True], ids=["copy", "same file"])
def test_hidden_on_either_side_matches_nothing(user, c1, c3, hide, separately):
    pairs = []
    for n in (1, 2):
        item = make(user, c1, f"EV-800{n}", f"same {n}")
        there = make(user, c3, f"EV-877{n}", f"same {n}") if separately else transfer.copy_item_to_case(
            source_proceeding=c1, target_proceeding=c3, item=item, user=user).target
        assert found(c1, item, c3) and found(c3, there, c1)
        pairs.append((item, there))
    (first, first_there), (second, second_there) = pairs
    hide(c3, first_there)
    assert found(c1, first, c3) == []
    hide(c1, second)
    assert found(c3, second_there, c1) == []
    assert found(c1, second, c3) == [], "nor is an item asked about by a case that may not see it"


def test_a_hidden_version_is_neither_matched_nor_hinted_at(user, c1, c3):
    item = make(user, c1, "EV-8001", "same")
    own = make(user, c3, "EV-8777", "same")
    make(user, c3, "EV-8777", "newer")
    (match,) = shared_items.in_case(c1, item, c3)
    assert match.other_version, "C3 has another version"
    newer = own.versions.get(number=2).blob.sha256
    withdraw(c3, own, newer)
    (match,) = shared_items.in_case(c1, item, c3)
    assert not match.other_version, "a version C3 may not see gives no hint"
    withdraw(c3, own, item.versions.get().blob.sha256)
    UseGrant.objects.filter(acquisition__blob__sha256=newer, proceeding=c3).update(status=UseGrant.Status.APPROVED)
    assert found(c1, item, c3) == [], "the matching version is hidden, though the item is not"
    assert send(c1, c3, item, user)["already"] == [], "and sending does not name it either"


def test_sending_says_already_there_exactly_when_the_newest_file_is(user, c1, c3):
    item, own = make(user, c1, "EV-8001", "same"), make(user, c3, "EV-8777", "same")
    assert send(c1, c3, item, user)["already_map"] == {"EV-8001": own.label}
    make(user, c1, "EV-8001", "a newer file")
    res = send(c1, c3, item, user)
    assert res["already"] == [] and res["sent"], "an older version there does not stop the newer one"
    assert send(c1, c3, item, user)["already_map"] == {"EV-8001": res["sent"][0]["to_label"]}


def test_item_without_a_file_is_already_there_once_sent(user, c1, c3):
    item = make(user, c1, "EV-8001", "x")
    ExtractionRun.objects.filter(version__evidence_item=item).delete()
    DocumentVersion.objects.filter(evidence_item=item).delete()
    copy = send(c1, c3, item, user)["sent"][0]["to_label"]
    assert send(c1, c3, item, user)["already_map"] == {"EV-8001": copy}


def test_number_of_a_hidden_own_item_never_stands_for_a_shared_one(user, c1, c3):
    own = make(user, c1, "EV-8001", "own")
    copy = transfer.copy_item_to_case(source_proceeding=c1, target_proceeding=c3, item=own, user=user).target
    foreign, version, _ = make_source(user, Proceeding.objects.get(code="C2"), "EV-8001", PAGE, blob_seed="foreign")
    grant(user, c1, foreign, version.blob)
    withdraw(c1, own)
    assert found(c1, foreign, c3) == []
    assert found(c3, copy, c1) == []


def test_queries_do_not_grow_with_the_list(user, c1, c3):
    def fill(start, count):
        for n in range(start, start + count):
            item = make(user, c1, f"EV-9{n:03}", f"file {n}")
            if n % 2:
                make(user, c3, f"EV-9{n:03}", f"file {n}")
            else:
                transfer.copy_item_to_case(source_proceeding=c1, target_proceeding=c3, item=item, user=user)

    def count():
        items = list(EvidenceItem.objects.filter(proceeding=c1, label__startswith="EV-9"))
        with CaptureQueriesContext(connection) as ctx:
            rows = shared_items.matches(c1, items, c3)
        assert len(rows) == len(items)
        return len(ctx)

    fill(0, 4)
    few = count()
    fill(4, 16)
    assert count() == few


# ---------------------------------------------------------------- "already held elsewhere", after an import


def told_elsewhere(client, data, case="C1"):  # noqa: F811
    res = upload(client, data, proceeding=case)
    assert res.status_code == 201, res.content
    return res.json()["duplicate_elsewhere"]


@pytest.mark.parametrize("hide", [seal, withdraw, bin_it], ids=["sealed", "withdrawn", "trashed"])
def test_import_does_not_hint_at_an_identical_file_that_is_hidden(client, user, c1, c3, hide):  # noqa: F811
    data = fixtures.text_pdf([["The same letter"]])
    label = upload(client, data, proceeding="C3").json()["label"]
    held = EvidenceItem.objects.get(proceeding=c3, label=label)
    hide(c3, held)
    assert told_elsewhere(client, data) is False
    assert told_elsewhere(client, data, "C2") is True, "C1's own copy may be seen, so it counts"


def test_import_does_not_hint_at_this_cases_own_hidden_file(client, user, c1):  # noqa: F811
    data = fixtures.text_pdf([["The same letter"]])
    seal(c1, EvidenceItem.objects.get(proceeding=c1, label=upload(client, data).json()["label"]))
    assert told_elsewhere(client, data) is False


def test_import_says_so_for_the_inbox_unless_sealed_or_trashed_there(client, user):  # noqa: F811
    data = fixtures.text_pdf([["The same letter"]])
    label = upload(client, data, proceeding="inbox").json()["label"]
    waiting = EvidenceItem.objects.get(proceeding=None, label=label)
    assert told_elsewhere(client, data) is True
    seal(None, waiting)
    EvidenceItem.objects.filter(proceeding__code="C1").update(trashed_at=timezone.now())
    assert told_elsewhere(client, data, "C2") is False
