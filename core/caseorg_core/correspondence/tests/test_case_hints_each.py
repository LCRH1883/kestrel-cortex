"""Which case each message of a page seems to belong to (``GET inbox/case-hints?each=1``): the same answer whatever
else is on the page, ties said to be ties, nothing from sealed items, never you as the reason. Synthetic data only."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.correspondence.models import CorrespondenceParticipant
from caseorg_core.documents.models import Acquisition
from caseorg_core.review.models import InboxEntry, Restriction

from .test_case_hints import ADJUSTER, STRANGER, add_mail, eml, file_in, hints, me  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db
START = "<start@insurer.example.invalid>"


def each(client, *ids):
    r = client.get("/api/inbox/case-hints", {"ids": ",".join(map(str, ids)), "each": "1"})
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["items"] == len(ids) and set(body["each"]) == {str(i) for i in ids}
    return body["each"]


def test_a_filed_message_on_the_same_page_still_counts(client, me):  # noqa: F811
    first = add_mail(client, eml("Roof survey", ADJUSTER, message_id=START))
    file_in(client, first, "C3")
    reply = add_mail(client, eml("Re: Roof survey", ADJUSTER, in_reply_to=START))
    other = add_mail(client, eml("Unrelated", "Nobody <nobody@example.invalid>"))

    alone = each(client, reply)[str(reply)]
    page = each(client, first, reply, other)

    assert alone == {"clear": True, "suggestions": [{"proceeding": "C3", "reasons": [
        {"kind": "thread", "short": "Same thread", "text": "1 other email in the same thread is in this case."},
        {"kind": "correspondent", "short": "Earlier emails",
         "text": "1 email with riley@insurer.example.invalid is in this case."},
    ]}]}
    assert page[str(reply)] == alone
    assert page[str(other)] == {"clear": False, "suggestions": []}
    assert page[str(first)]["suggestions"] == [], "it is already in its case"


def test_two_copies_of_one_email_both_get_the_answer(client, me):  # noqa: F811
    file_in(client, add_mail(client, eml("Roof survey", ADJUSTER, message_id=START)), "C3")
    one = add_mail(client, eml("Re: Roof survey", ADJUSTER, in_reply_to=START))
    a = Acquisition.objects.get(pk=one)
    two = Acquisition.objects.create(evidence_item=a.evidence_item, blob=a.blob, original_filename="again.eml",
                                     request_id="second-receipt-of-it", created_by=a.created_by)
    InboxEntry.objects.create(acquisition=two)
    page = each(client, one, two.pk)
    assert page[str(one)] == page[str(two.pk)]
    assert page[str(one)]["suggestions"][0]["proceeding"] == "C3"
    assert hints(client, one, two.pk)[1][0]["matched"] == 2


def test_a_sealed_item_is_never_part_of_a_reason(client, me, user):  # noqa: F811
    first = add_mail(client, eml("Roof survey", ADJUSTER, message_id=START))
    file_in(client, first, "C3")
    reply = add_mail(client, eml("Re: Roof survey", ADJUSTER, in_reply_to=START))
    item = Acquisition.objects.get(pk=first).evidence_item
    seal = Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user)
    assert each(client, reply)[str(reply)]["suggestions"] == []
    assert hints(client, reply)[1] == []
    # Sealed for another case only: it still counts here.
    seal.proceedings.add(Proceeding.objects.get(code="C1"))
    assert each(client, reply)[str(reply)]["suggestions"][0]["proceeding"] == "C3"


def test_familiar_addresses_do_not_outrank_a_court_file_number(client, me):  # noqa: F811
    people = [f"Person {n} <p{n}@example.invalid>" for n in range(3)]
    for n in range(3):
        for person in people:
            file_in(client, add_mail(client, eml(f"Note {n}", person)), "C1")
    m = add_mail(client, eml("Hearing, file S-DEMO-0002", people[0], to=", ".join(people[1:])))
    answer = each(client, m)[str(m)]
    assert [s["proceeding"] for s in answer["suggestions"]] == ["C2", "C1"]
    assert answer["clear"] is True and answer["suggestions"][0]["reasons"][0]["short"] == "Court file number"
    assert hints(client, m)[1][0]["proceeding"] == "C2"


def test_two_equal_cases_are_a_tie(client, me):  # noqa: F811
    first = add_mail(client, eml("Roof survey", ADJUSTER, message_id=START))
    file_in(client, first, "C1", "C3")
    reply = add_mail(client, eml("Re: Roof survey", ADJUSTER, in_reply_to=START))
    answer = each(client, reply)[str(reply)]
    assert answer["clear"] is False
    assert {s["proceeding"] for s in answer["suggestions"]} == {"C1", "C3"}
    assert {s["reasons"][0]["kind"] for s in answer["suggestions"]} == {"thread"}


def test_you_as_a_party_are_no_reason(client, me):  # noqa: F811
    you = Party.objects.create(name="Sam Owner", kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code="C2"), party=you,
                                   role=ProceedingParty.Role.PLAINTIFF, side=ProceedingParty.Side.OURS)
    m = add_mail(client, eml("Hello", STRANGER))
    people = CorrespondenceParticipant.objects.filter(correspondence__evidence_item__acquisitions=m)
    people.filter(address="sam.owner@example.invalid").update(party=you)
    assert each(client, m)[str(m)]["suggestions"] == []
    # Nor when the message came from another address of yours, not known as yours, but the same person.
    people.filter(address="casey@elsewhere.example.invalid").update(party=you)
    assert each(client, m)[str(m)]["suggestions"] == []


def test_files_from_one_import_do_not_depend_on_the_page(client, me):  # noqa: F811
    import uuid

    from caseorg_core.correspondence.fixtures import png

    r = client.post("/api/inbox/import", {
        "files": [SimpleUploadedFile(f"site-{n}.png", png(f"site {n}")) for n in range(3)],
        "request_id": uuid.uuid4().hex,
    }, format="multipart")
    one, two, three = (row["acquisition_id"] for row in r.json()["results"])
    file_in(client, one, "C2")
    alone = each(client, two)[str(two)]
    assert alone["suggestions"][0]["reasons"][0] == {
        "kind": "same_import", "short": "Same import", "text": "1 other file from the same import is in this case."}
    assert each(client, one, two, three)[str(two)] == alone


def test_a_page_takes_a_fixed_number_of_queries(client, me):  # noqa: F811
    file_in(client, add_mail(client, eml("Roof survey", ADJUSTER, message_id=START)), "C3")
    ids = [add_mail(client, eml(f"Re: Roof survey {n}", ADJUSTER, in_reply_to=START)) for n in range(8)]

    def queries(chosen):
        with CaptureQueriesContext(connection) as ctx:
            each(client, *chosen)
        return len(ctx.captured_queries)

    assert queries(ids) == queries(ids[:2]) <= 25


# The same faults in the present shape (no ``each``), which the filing panel uses.


def _import_files(client, n):
    import uuid

    from caseorg_core.correspondence.fixtures import png

    r = client.post("/api/inbox/import", {
        "files": [SimpleUploadedFile(f"site-{i}.png", png(f"site {i}")) for i in range(n)],
        "request_id": uuid.uuid4().hex,
    }, format="multipart")
    return [row["acquisition_id"] for row in r.json()["results"]]


@pytest.mark.parametrize("hidden", ["sealed item", "sealed copy", "withdrawn", "trashed"])
def test_a_reason_counts_only_what_the_case_may_see_now(client, me, user, hidden):  # noqa: F811
    from caseorg_core.documents import scope, trash
    from caseorg_core.documents.models import UseGrant
    from caseorg_core.review import grants

    one, two, new = _import_files(client, 3)
    file_in(client, one, "C2")
    file_in(client, two, "C2")
    assert hints(client, new)[1][0]["reasons"] == ["2 other files from the same import are in this case."]
    acq, c2 = Acquisition.objects.get(pk=two), Proceeding.objects.get(code="C2")
    if hidden.startswith("sealed"):
        target = {"item": acq.evidence_item} if hidden == "sealed item" else {"acquisition": acq}
        Restriction.objects.create(category=Restriction.Category.SEALED, created_by=user, **target)
    elif hidden == "withdrawn":
        grants.revoke(UseGrant.objects.get(acquisition=acq), reason="Wrong case", user=user)
    else:
        trash.trash(c2, acq.evidence_item, reason="", user=user)
    assert not scope.visible_items(c2).filter(pk=acq.evidence_item_id).exists()
    assert hints(client, new)[1][0]["reasons"] == ["1 other file from the same import is in this case."]


def test_present_shape_a_filed_message_in_the_selection_still_counts(client, me):  # noqa: F811
    first = add_mail(client, eml("Roof survey", ADJUSTER, message_id=START))
    file_in(client, first, "C3")
    reply = add_mail(client, eml("Re: Roof survey", ADJUSTER, in_reply_to=START))
    assert [s["proceeding"] for s in hints(client, first, reply)[1]] == ["C3"]


def test_present_shape_file_number_before_familiar_addresses(client, me):  # noqa: F811
    people = [f"Person {n} <p{n}@example.invalid>" for n in range(3)]
    for n in range(9):
        file_in(client, add_mail(client, eml(f"Note {n}", people[n % 3])), "C1")
    m = add_mail(client, eml("Hearing, file S-DEMO-0002", people[0], to=", ".join(people[1:])))
    assert [s["proceeding"] for s in hints(client, m)[1]] == ["C2", "C1"]


def test_present_shape_both_copies_match(client, me):  # noqa: F811
    one = add_mail(client, eml("Hearing", STRANGER))
    file_in(client, add_mail(client, eml("Note", STRANGER)), "C3")
    file_in(client, add_mail(client, eml("Other", ADJUSTER)), "C1")
    a = Acquisition.objects.get(pk=one)
    two = Acquisition.objects.create(evidence_item=a.evidence_item, blob=a.blob, original_filename="again.eml",
                                     request_id="another-receipt-of-it", created_by=a.created_by)
    assert hints(client, one, two.pk)[1][0]["matched"] == 2


def test_present_shape_you_are_no_reason(client, me):  # noqa: F811
    you = Party.objects.create(name="Sam Owner", kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code="C2"), party=you,
                                   role=ProceedingParty.Role.PLAINTIFF, side=ProceedingParty.Side.OURS)
    m = add_mail(client, eml("Hello", STRANGER))
    CorrespondenceParticipant.objects.filter(
        correspondence__evidence_item__acquisitions=m, address="sam.owner@example.invalid").update(party=you)
    assert hints(client, m)[1] == []
