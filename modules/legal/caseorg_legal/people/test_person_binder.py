"""A binder of one person's papers. Synthetic data only."""

from datetime import date
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases import merge
from caseorg_core.documents.models import UseGrant
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_legal.arguments.api_records import set_link
from caseorg_legal.arguments.models import RecordLink
from caseorg_legal.binders import services as binders
from caseorg_legal.binders.models import Binder, BinderEdition, ChatExhibit, ChatExhibitSource
from caseorg_legal.register.correspondence_models import CorrespondenceEntry

from . import person_binder, summary
from .summary_world import World, at, seal, trash

ADDRESS = "owen@example.test"


@pytest.fixture
def w(db):
    return World()


@pytest.fixture
def owen(w):
    return w.person("Owen Tran", ADDRESS)


def paged(version, pages=1, day=None):
    version.run.page_count = pages
    version.run.save(update_fields=["page_count"])
    return version


def url(w, person):
    return f"/api/proceedings/{w.case.code}/people/{person.pk}/binder"


def client(w):
    c = APIClient()
    c.force_authenticate(w.user)
    return c


def listed(w, person):
    answer = client(w).get(url(w, person))
    assert answer.status_code == 200, answer.content
    return answer.json()


def rows(w, person):
    return {r["label"]: r for r in listed(w, person)["rows"]}


def key(version):
    return f"v{version.pk}"


def make(w, person, *versions, audience="private", fingerprint=None, title="Owen Tran"):
    body = {"title": title, "audience": audience, "files": [key(v) for v in versions],
            "fingerprint": fingerprint or listed(w, person)["fingerprint"]}
    return client(w).post(url(w, person), body, format="json")


def private(w, version, state="asserted"):
    return PrivilegeAssessment.objects.create(item=version.evidence_item, state=state, reviewer=w.user,
                                              reviewed_at=timezone.now())


# ------------------------------------------------------------------ what is offered


def test_each_file_is_once_in_its_first_group_with_every_reason(w, owen):
    transcript = paged(w.file(), 48)
    w.transcript(owen, date(2025, 9, 18), transcript)
    w.name(owen, transcript)
    memo = paged(w.file(day=date(2024, 5, 8)), 2)
    w.account(w.event(date(2024, 5, 8), roles=[(owen, "actor")]), version=memo)
    w.name(owen, memo)
    his = paged(w.file())
    w.account(w.event(date(2024, 5, 9)), owen, his)
    sent = paged(w.email(ADDRESS, at=at(2024, 5, 8, 20), area=""))
    got = paged(w.email("else@example.test", [ADDRESS], at=at(2024, 5, 7, 20), area=""))
    fax = paged(w.file())
    w.name(owen, fax)

    found = listed(w, owen)["rows"]
    assert [(r["label"], r["group"]) for r in found] == [
        (transcript.evidence_item.label, "statements"), (his.evidence_item.label, "statements"),
        (memo.evidence_item.label, "events"), (got.evidence_item.label, "messages"),
        (sent.evidence_item.label, "messages"), (fax.evidence_item.label, "names")]
    assert [r["reasons"] for r in found] == [
        ["They are the witness", "Names them"], ["Their account of: Something made up"],
        ["Source of: Something made up", "Names them"], ["They received it"], ["They sent it"], ["Names them"]]
    assert (found[0]["date"], found[0]["pages"], found[-1]["date"]) == ("2025-09-18", 48, None)
    assert not any(r["problem"] or r["not_for_court"] or r["cleared"] for r in found)


def test_the_files_of_the_files_tab_are_all_offered(w, owen):
    linked, memo = paged(w.file()), paged(w.file())
    set_link(w.user, w.case, ("person", owen), ("evidence", linked.evidence_item), linked=True)
    w.account(w.event(date(2024, 5, 8), roles=[(owen, "mentioned")]), version=memo)
    counted = summary.CaseRecords(w.case).files[owen.pk]
    assert {v.evidence_item_id for v in (linked, memo)} == set(counted)
    assert rows(w, owen).keys() == {linked.evidence_item.label, memo.evidence_item.label}


def test_an_email_held_twice_is_offered_once_as_evidence(w, owen):
    same = f"{uuid4().hex}@example.test"
    w.email(ADDRESS, at=at(2024, 5, 8), message_id=same)
    kept = paged(w.email(ADDRESS, at=at(2024, 5, 8), message_id=same, area=""))
    assert rows(w, owen).keys() == {kept.evidence_item.label}


def test_what_cannot_go_in_yet_says_why_and_is_refused(w, owen):
    mailbox = paged(w.email(ADDRESS, at=at(2024, 5, 8)))
    chat = w.chat(("Owen", owen, 3, at(2024, 5, 9)))
    unread = w.file()
    w.name(owen, unread)
    letter = CorrespondenceEntry.objects.create(
        proceeding=w.case, subject="Notice", status="sent", channel="letter", sent_on=date(2024, 5, 1),
        from_entries=[{"kind": "person", "id": owen.pk}], created_by=w.user)
    found = listed(w, owen)["rows"]
    assert {(r["label"], r["fix"]) for r in found} == {
        (mailbox.evidence_item.label, "Open it"), (chat.version.evidence_item.label, "Open chat"),
        (unread.evidence_item.label, "Open file"), ("", "Open letter")}
    assert all(r["problem"] for r in found)
    for version in (mailbox, chat.version, unread):
        assert make(w, owen, version).status_code == 400
    assert letter.pk and not Binder.objects.exists()


def test_an_exhibit_copy_stands_for_the_chat(w, owen):
    chat = w.chat(("Owen", owen, 3, at(2024, 5, 9)))
    copy = paged(w.file(), 2)
    exhibit = ChatExhibit.objects.create(proceeding=w.case, evidence_item=copy.evidence_item, version=copy,
                                         title="Copy", pdf_sha256="0" * 64, pages=2, created_by=w.user)
    ChatExhibitSource.objects.create(exhibit=exhibit, source_version=chat.version, generation=1, from_seq=1, to_seq=3)
    [row] = listed(w, owen)["rows"]
    assert row["label"] == copy.evidence_item.label and row["reasons"] == ["Exhibit copy of a chat they wrote in"]


def test_hidden_files_leave_no_trace(w, owen):
    plain = paged(w.file())
    w.name(owen, plain)
    before = listed(w, owen)
    for hide in (lambda v: seal(v, w.user), trash):
        hidden = paged(w.file())
        w.name(owen, hidden)
        w.account(w.event(date(2024, 5, 8), roles=[(owen, "actor")]), version=hidden)
        hide(hidden)
        assert make(w, owen, plain, hidden, fingerprint=before["fingerprint"]).status_code == 400
    email = paged(w.email(ADDRESS, at=at(2024, 5, 8), area=""))
    seal(email, w.user)
    other = paged(w.file(case=World("other").case))
    w.name(owen, other)
    assert listed(w, owen) == before


def test_a_merged_persons_files_are_the_kept_ones(w, owen):
    dup, file = w.person("O. Tran"), paged(w.file())
    w.name(dup, file)
    merge.merge(merged=dup, kept=owen, user=w.user)
    assert rows(w, owen).keys() == {file.evidence_item.label} == rows(w, dup).keys()


def test_someone_not_in_the_case_has_no_binder(w):
    stranger = World("other").person("Someone Else")
    assert client(w).get(url(w, stranger)).status_code == 404
    assert client(w).post(url(w, stranger), {}, format="json").status_code == 404


def test_the_number_of_queries_does_not_grow(w, owen):
    def add():
        w.name(owen, paged(w.file()))
        w.account(w.event(date(2024, 5, 8), roles=[(owen, "actor")]), version=paged(w.file()))
        w.transcript(owen, date(2025, 9, 18), paged(w.file()))
        paged(w.email(ADDRESS, at=at(2024, 5, 8), area=""))
        w.chat(("Owen", owen, 3, at(2024, 5, 9)))

    def count():
        with CaptureQueriesContext(connection) as found:
            person_binder.choose(w.case, owen.pk)
        return len(found)

    add()
    count()  # what is read once per process
    few = count()
    for _ in range(8):
        add()
    assert count() == few


# ------------------------------------------------------------------ making it


def test_a_new_draft_with_a_tab_sheet_before_each_file_in_the_order_sent(w, owen):
    first, second = paged(w.file(), 2), paged(w.file(), 3)
    for version in (first, second):
        w.name(owen, version)
    answer = make(w, owen, second, first, title="  Owen's papers ")
    assert answer.status_code == 201, answer.content
    edition = BinderEdition.objects.get(pk=answer.json()["edition"])
    assert (edition.status, edition.binder.title, edition.binder.audience) == ("draft", "Owen's papers", "private")
    leaves = [(x.leaf, x.tab, x.kind, x.version_id, x.source_page, x.note) for x in edition.leaves.order_by("leaf")]
    assert leaves == [(1, "1", "cover", None, None, ""), *[(1 + p, "1", "source", second.pk, p, "") for p in (1, 2, 3)],
                      (5, "2", "cover", None, None, ""), *[(5 + p, "2", "source", first.pk, p, "") for p in (1, 2)]]
    link = RecordLink.objects.get()
    assert {link.first_kind, link.second_kind} == {"binder", "person"}


def test_a_changed_list_is_refused(w, owen):
    file = paged(w.file())
    w.name(owen, file)
    shown = listed(w, owen)["fingerprint"]
    private(w, file)
    answer = make(w, owen, file, fingerprint=shown)
    assert answer.status_code == 409 and answer.json()["detail"] == person_binder.CHANGED
    assert not Binder.objects.exists()


@pytest.mark.parametrize("state", ["asserted", "disputed", "potential"])
def test_not_for_court_may_go_only_in_your_own_binder(w, owen, state):
    file = paged(w.file())
    w.name(owen, file)
    private(w, file, state)
    assert rows(w, owen)[file.evidence_item.label]["not_for_court"]
    assert make(w, owen, file, audience="shareable").status_code == 400
    assert not Binder.objects.exists()
    assert make(w, owen, file).status_code == 201


def test_a_file_not_cleared_for_sharing_goes_in_but_cannot_be_frozen(w, owen):
    file, cleared = paged(w.file()), paged(w.file())
    for version in (file, cleared):
        w.name(owen, version)
    UseGrant.objects.filter(acquisition=cleared.acquisition).update(audience="shareable")
    found = rows(w, owen)
    assert (found[file.evidence_item.label]["cleared"], found[cleared.evidence_item.label]["cleared"]) == (False, True)
    edition = BinderEdition.objects.get(pk=make(w, owen, file, audience="shareable").json()["edition"])
    with pytest.raises(binders.MappingError, match="not cleared for sharing"):
        binders.freeze(edition, w.user)


def test_a_frozen_edition_is_untouched_and_the_new_binder_is_another(w, owen):
    file = paged(w.file())
    w.name(owen, file)
    old = BinderEdition.objects.get(pk=make(w, owen, file).json()["edition"])
    frozen = binders.freeze(old, w.user)
    before = (frozen.manifest_sha256, frozen.leaves.count())
    new = BinderEdition.objects.get(pk=make(w, owen, file).json()["edition"])
    old.refresh_from_db()
    assert new.binder_id != old.binder_id and (old.manifest_sha256, old.leaves.count()) == before
    assert old.is_frozen and not new.is_frozen


def test_all_of_it_or_nothing(w, owen, monkeypatch):
    first, second = paged(w.file()), paged(w.file())
    for version in (first, second):
        w.name(owen, version)
    real = binders.add_leaves

    def stops(edition, **kwargs):
        if kwargs.get("version") == second:
            raise binders.MappingError("Stopped.")
        return real(edition, **kwargs)

    monkeypatch.setattr(binders, "add_leaves", stops)
    assert make(w, owen, first, second).json() == {"detail": "Stopped."}
    assert not Binder.objects.exists() and not RecordLink.objects.exists()


def test_too_many_pages_or_a_file_twice_or_none(w, owen):
    big, small = paged(w.file(), person_binder.MAX_PAGES), paged(w.file())
    for version in (big, small):
        w.name(owen, version)
    assert "2,000 pages" in make(w, owen, big, small).json()["detail"]
    assert make(w, owen, small, small).status_code == 400
    assert make(w, owen).status_code == 400
    assert make(w, owen, big).status_code == 201
