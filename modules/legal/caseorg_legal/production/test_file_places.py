"""Settings → Diagnostics: files with a problem, and every place each one is used. Made-up cases only."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.documents import file_places
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.drafts import services as drafts
from caseorg_core.drafts.models import DocumentSourceLink, WorkingDocument
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import Restriction
from caseorg_legal.binders.models import Binder, BinderEdition, BinderLeaf

from . import services

pytestmark = pytest.mark.django_db
URL = "/api/settings/diagnostics/files"
FAILED = ExtractionRun.Status.FAILED


@pytest.fixture
def staff(world, client):
    world.user.is_staff = True
    world.user.save()
    return client


def broken(world, **more):
    return world.item(run=FAILED, **more)


def draft(world, title, *versions):
    doc = drafts.create_document(proceeding=world.case, user=world.user, title=title, content="Text",
                                 origin=WorkingDocument.Origin.BLANK, kind=WorkingDocument.Kind.DRAFT)
    for position, version in enumerate(versions, start=1):
        DocumentSourceLink.objects.create(revision=doc.head, position=position, version=version)
    return doc


def binder(world, title, version, number=1, owner=None):
    owner = owner or Binder.objects.create(proceeding=world.case, title=title, created_by=world.user)
    edition = BinderEdition.objects.create(binder=owner, number=number)
    BinderLeaf.objects.create(edition=edition, volume=1, leaf=1, version=version, source_page=1)
    return owner, edition


def where(client, item):
    (row,) = [f for f in client.get(URL).json()["files"] if f["label"] == item.label]
    return {p["name"]: p["url"] for p in row["where"]}


def test_every_place_is_named_with_its_link(world, staff):
    item, version = broken(world, title="Damaged letter")
    world.item()  # nothing wrong with this one
    letter = draft(world, "Reply", version)
    owner, _ = binder(world, "Hearing", version)
    _, second = binder(world, "Hearing", version, number=2, owner=owner)
    production = services.create_production(world.case, title="First set", user=world.user)
    services.add_entry(production.editions.get(), version)

    assert where(staff, item) == {
        f"{item.label} in PRD1 · Alpha v. Beta": f"/c/PRD1/evidence/{item.label}",
        "Draft “Reply”": f"/c/PRD1/drafts/{letter.id}",
        "Binder “Hearing”, editions 1, 2": f"/c/PRD1/binders?edition={second.id}",
        "Production “First set”, edition 1": f"/c/PRD1/productions?edition={production.editions.get().id}",
    }
    body = staff.get(URL).json()
    assert (len(body["files"]), body["total"], body["hidden"]) == (1, 1, 0)


def test_a_file_read_well_since_is_not_listed(world, staff):
    _, version = broken(world)
    ExtractionRun.objects.create(version=version, generation=2, profile="synthetic", status=ExtractionRun.Status.READY)
    assert staff.get(URL).json() == {"files": [], "total": 0, "hidden": 0}


def test_a_file_shared_by_two_cases_names_both_but_never_opens_the_wrong_one(world, staff):
    item, _ = broken(world)
    acquisition = item.acquisitions.get()
    UseGrant.objects.create(acquisition=acquisition, proceeding=world.other, status=UseGrant.Status.APPROVED,
                            reviewed_by=world.user, reviewed_at=timezone.now())
    EvidenceItem.objects.filter(pk=item.pk).update(proceeding=world.case)
    other = f"{item.label} in PRD2 · Gamma v. Delta"
    assert where(staff, item)[other] == f"/c/PRD2/evidence/{item.label}"
    EvidenceItem.objects.create(label=item.label, title="Its own", created_by=world.user, proceeding=world.other)
    assert where(staff, item)[other] is None


def test_trash_deleted_cases_and_the_inbox(world, staff):
    thrown, _ = broken(world)
    EvidenceItem.objects.filter(pk=thrown.pk).update(trashed_at=timezone.now())
    waiting, _ = broken(world, grant=False)
    gone, _ = broken(world, case=world.other)
    world.other.trashed_at = timezone.now()
    world.other.save()
    assert where(staff, thrown) == {"Trash of PRD1 · Alpha v. Beta": "/c/PRD1/evidence"}
    assert where(staff, waiting) == {"Evidence Inbox": "/inbox"}
    assert where(staff, gone) == {"Deleted case PRD2 · Gamma v. Delta": None}


def test_sealed_and_withdrawn_files_are_only_counted(world, staff):
    sealed, version = broken(world, title="Sealed name")
    withdrawn, _ = broken(world, title="Withdrawn name", status=UseGrant.Status.REVOKED)
    waiting, _ = broken(world, title="Sealed in the inbox", grant=False)
    draft(world, "Reply", version)
    for item in (sealed, waiting):
        Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=world.user)
    assert staff.get(URL).json() == {"files": [], "total": 3, "hidden": 3}
    EvidenceItem.objects.filter(pk=sealed.pk).update(trashed_at=timezone.now())
    assert staff.get(URL).json()["hidden"] == 3


def test_a_draft_title_does_not_give_away_a_hidden_source(world, staff):
    item, version = broken(world)
    secret, hidden = world.item(title="Sealed settlement offer")
    draft(world, "On the Sealed settlement offer", version, hidden)
    assert "Draft “On the Sealed settlement offer”" in where(staff, item)
    Restriction.objects.create(item=secret, category=Restriction.Category.SEALED, created_by=world.user)
    assert "settlement" not in str(where(staff, item))


def test_only_staff(world, client):
    assert client.get(URL).status_code == 403


def test_a_place_that_cannot_be_worked_out_does_not_take_the_list_down(world, staff):
    item, _ = broken(world)
    file_places.register("test_broken", lambda *a: 1 / 0)
    try:
        assert len(where(staff, item)) == 1
    finally:
        file_places.unregister("test_broken")


def test_more_files_do_not_mean_more_queries(world, staff):
    def add(n):
        _, version = broken(world)
        draft(world, f"Draft {n}", version)
        binder(world, f"Binder {n}", version)

    def queries():
        with CaptureQueriesContext(connection, ) as seen:
            assert staff.get(URL).status_code == 200
        return len(seen)

    add(0)
    one = queries()
    for n in range(1, 8):
        add(n)
    assert queries() == one
