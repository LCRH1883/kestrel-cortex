"""Where a file is used, in the legal product: each kind, what stays hidden, and what the guards still see."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.documents import item_uses, kept_uses, release
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.transcripts.models import Transcript
from caseorg_legal.binders import services as binder_services
from caseorg_legal.binders.models import Binder, BinderEdition, BinderLeaf, CourtExhibit
from caseorg_legal.testimony.models import Excerpt

from . import schedule, services
from .models import PrivilegeScheduleRow

pytestmark = pytest.mark.django_db


def uses(client, item, code="PRD1"):
    res = client.get(f"/api/proceedings/{code}/evidence/{item.label}/overview?v=2")
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["total"] == sum(len(g["links"]) for g in body["groups"]) and body["incomplete"] is False
    return {link["kind"]: link for g in body["groups"] for link in g["links"]}


def share(world, item):
    """The same item, permitted in the other case too."""
    for acquisition in item.acquisitions.all():
        UseGrant.objects.create(acquisition=acquisition, proceeding=world.other, status=UseGrant.Status.APPROVED,
                                reviewed_by=world.user, reviewed_at=timezone.now())


def seal(world, version):
    acquisition = version.evidence_item.acquisitions.get(blob=version.blob)
    return Restriction.objects.create(acquisition=acquisition, category="sealed", created_by=world.user)


def in_binder(world, version, *, freeze=False, title="Trial binder"):
    owner = Binder.objects.create(proceeding=world.case, title=title, created_by=world.user)
    edition = BinderEdition.objects.create(binder=owner, number=1)
    BinderLeaf.objects.create(edition=edition, volume=2, tab="7", leaf=1, version=version, source_page=1)
    return binder_services.freeze(edition, world.user) if freeze else edition


def in_exhibit(world, version):
    return CourtExhibit.objects.create(proceeding=world.case, hearing="Chambers", designation="Exhibit 12",
                                       evidence_item=version.evidence_item, version=version, status="marked")


def in_production(world, version, *, freeze=False):
    edition = services.create_production(world.case, title="First list", user=world.user).editions.get()
    services.add_entry(edition, version)
    return services.freeze(edition, world.user) if freeze else edition


def in_privilege_list(world, version, *, approve=False):
    item = version.evidence_item
    PrivilegeAssessment.objects.create(
        item=item, version=version, proceeding=world.case, state=PrivilegeAssessment.State.ASSERTED,
        grounds=["solicitor_client"], private_rationale="Private words", approved_public_description="Letter",
        reviewer=world.user, reviewed_at=timezone.now())
    EvidenceItem.objects.filter(pk=item.pk).update(document_date="2024-05-03")
    made = schedule.start(world.case, world.user)
    return schedule.approve(made, world.user, checked=True) if approve else made


def in_excerpts(world, version):
    transcript = Transcript.objects.create(
        label="TR-0901", evidence_item=version.evidence_item, version=version,
        run=version.extraction_runs.get(), title="Synthetic", created_by=world.user)
    for line in (1, 5):
        Excerpt.objects.create(proceeding=world.case, transcript=transcript, from_page=1, from_line=line, to_page=1,
                               to_line=line + 1, note="Private note", created_by=world.user)
    return transcript


KINDS = {
    "binder": in_binder, "court_exhibit": in_exhibit, "production": in_production,
    "privilege_list": in_privilege_list, "excerpts": in_excerpts,
}


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_is_shown_here_never_for_a_hidden_version_or_in_another_case(world, client, kind):
    item, version = world.item()
    share(world, item)
    KINDS[kind](world, version)
    found = uses(client, item)
    assert set(found) == {kind} and found[kind]["locked"] is False
    assert "Private" not in str(found)
    assert uses(client, item, "PRD2") == {}, "a record of one case is never named in another"

    world.version(item, "a later copy")  # the item stays open through another version
    limit = seal(world, version)
    assert uses(client, item) == {}
    limit.active = False
    limit.save()
    assert set(uses(client, item)) == {kind}


def test_words_and_links_of_each_kind(world, client):
    item, version = world.item()
    edition = in_binder(world, version)
    BinderLeaf.objects.create(edition=edition, volume=3, tab="", leaf=1, version=version, source_page=1)
    in_exhibit(world, version)
    made = in_production(world, version, freeze=True)
    transcript = in_excerpts(world, version)
    found = {kind: (row["title"], row["detail"], row["locked"], row["url"]) for kind, row in uses(client, item).items()}
    assert found == {
        "court_exhibit": ("Exhibit 12", "Court exhibit, marked · Chambers", False,
                          "/c/PRD1/binders?q=Exhibit%2012"),
        "binder": ("Trial binder, edition 1", "Volume 2, tab 7 · Volume 3", False,
                   f"/c/PRD1/binders?edition={edition.id}"),
        "production": ("First list, edition 1", "Production · P-0001", True,
                       f"/c/PRD1/productions?edition={made.id}"),
        "excerpts": ("Excerpts for court, TR-0901", "2 excerpts", False, f"/c/PRD1/transcripts?t={transcript.id}"),
    }
    # The older list keeps its wording and has none of the new kinds.
    old = client.get(f"/api/proceedings/PRD1/evidence/{item.label}/overview").json()
    assert [(g["heading"], [link["title"] for link in g["links"]]) for g in old] == [
        ("Binders", ["Trial binder · Edition 1"])]


def test_a_withdrawn_exhibit_is_not_listed(world, client):
    item, version = world.item()
    exhibit = in_exhibit(world, version)
    exhibit.status = "withdrawn"
    exhibit.save()
    assert uses(client, item) == {}


LOCKED = {"binder": in_binder, "production": in_production}


@pytest.mark.parametrize("kind", LOCKED)
def test_a_locked_record_is_marked_and_still_counts_for_guards_when_hidden(world, client, kind):
    item, version = world.item()
    LOCKED[kind](world, version, freeze=True)
    assert uses(client, item)[kind]["locked"] is True
    assert [k["blocks_delete"] for k in kept_uses.everywhere(item)] == [True]
    world.version(item, "a later copy")
    seal(world, version)
    assert uses(client, item) == {}
    assert len(kept_uses.everywhere(item)) == 1, "a guard counts what a screen may not show"


def test_an_approved_privilege_list_is_locked_and_kept(world, client):
    item, version = world.item()
    in_privilege_list(world, version, approve=True)
    assert uses(client, item)["privilege_list"]["locked"] is True
    assert [k["kind"] for k in kept_uses.everywhere(item)] == ["approved_privilege_list"]
    assert PrivilegeScheduleRow.objects.filter(item=item).exists()


def test_a_guard_fails_when_a_provider_fails(world, monkeypatch):
    """Whether a file may leave its case is never decided on half an answer."""
    item, _ = world.item()
    EvidenceItem.objects.filter(pk=item.pk).update(proceeding=world.case)
    item.refresh_from_db()
    UseGrant.objects.filter(acquisition__evidence_item=item).update(status=UseGrant.Status.REVOKED)
    assert kept_uses.everywhere(item) == []
    real = item_uses._REGISTRY["binders"]
    monkeypatch.setitem(item_uses._REGISTRY, "binders",
                        item_uses.Provider(real.shown, real.order, kept=lambda p, i: 1 / 0, places=real.places))
    with pytest.raises(ZeroDivisionError):
        kept_uses.everywhere(item)
    assert kept_uses.everywhere(item, skip=("binders",)) == []
    assert "could not be checked" in str([h.text for h in release.holds([item])])
    assert kept_uses.found(world.case, item) == [], "the list a person reads is still given"


def test_more_files_do_not_mean_more_queries(world):
    def add(n):
        item, version = world.item()
        in_binder(world, version, title=f"Binder {n}")
        CourtExhibit.objects.create(proceeding=world.case, designation=f"Exhibit {n}", evidence_item=item)
        in_production(world, version)
        return item

    def queries(items):
        with CaptureQueriesContext(connection) as seen:
            answer = item_uses.shown(world.user, world.case, items, strict=True)
        assert all(len(answer.uses[i.pk]) == 3 for i in items)
        return len(seen)

    items = [add(0)]
    one = queries(items)
    items += [add(n) for n in range(1, 8)]
    assert queries(items) == one


# ------------------------------------------------------------------ erasing for good


def erase(client, item, code="PRD1"):
    assert client.post(f"/api/proceedings/{code}/evidence/{item.label}/trash", {"reason": "x"},
                       format="json").status_code == 200
    res = client.post(f"/api/proceedings/{code}/trash/{item.label}/erase", {"confirm": item.label}, format="json")
    assert res.status_code == 400, res.content
    assert EvidenceItem.objects.filter(pk=item.pk).exists()
    return res.json()["detail"]


def test_a_refused_erase_names_the_record_that_holds_the_file(world, client):
    item, version = world.item()
    in_production(world, version, freeze=True)
    said = erase(client, item)
    assert "production edition 1 of First list" in said and "binder" not in said, said


def test_a_refused_erase_still_names_a_frozen_binder(world, client):
    item, version = world.item()
    in_exhibit(world, version)
    in_binder(world, version, freeze=True)
    said = erase(client, item)
    assert "binder edition 1 of Trial binder" in said and "Exhibit 12" not in said, said


def test_a_refused_erase_never_names_another_cases_record(world, client):
    item, version = world.item()
    share(world, item)
    in_production(world, version, freeze=True)
    said = erase(client, item, "PRD2")
    assert "First list" not in said and "production" not in said and "PRD1" not in said and "binder" not in said, said
