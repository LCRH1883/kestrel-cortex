"""Inbox → File in a case: suggesting a case from the thread, the court file number, the parties and past
correspondents (``review.case_hints``). No AI. Synthetic data only; addresses use the .invalid domain."""

import uuid
from email.message import EmailMessage

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.cases.models import Party
from caseorg_core.correspondence.models import CorrespondenceParticipant, MailAccount
from caseorg_core.documents.models import Acquisition

pytestmark = pytest.mark.django_db

ME = "Sam Owner <sam.owner@example.invalid>"
ADJUSTER = "Riley Adjuster <riley@insurer.example.invalid>"
STRANGER = "Casey Stranger <casey@elsewhere.example.invalid>"


def eml(subject, sender, to=ME, message_id=None, in_reply_to=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, to, subject
    m["Date"] = "Mon, 06 May 2024 09:00:00 -0700"
    m["Message-ID"] = message_id or f"<{uuid.uuid4().hex}@example.invalid>"
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = in_reply_to
    m.set_content("Synthetic message for a test.")
    return m.as_bytes()


def add_mail(client, data):
    r = client.post("/api/imports/mail-files", {
        "files": [SimpleUploadedFile("m.eml", data)], "request_ids": [uuid.uuid4().hex],
    }, format="multipart")
    assert r.status_code == 200, r.content
    label = r.json()["results"][0]["label"]
    return Acquisition.objects.get(evidence_item__label=label).id


def file_in(client, acq_id, *codes):
    r = client.post("/api/inbox/bulk", {"ids": [acq_id], "action": "assign", "proceedings": list(codes)}, format="json")
    assert r.status_code == 200, r.content


def hints(client, *ids):
    r = client.get("/api/inbox/case-hints", {"ids": ",".join(map(str, ids))})
    assert r.status_code == 200, r.content
    return {s["proceeding"]: s for s in r.json()["suggestions"]}, r.json()["suggestions"]


@pytest.fixture
def me(user):
    MailAccount.objects.create(name="Mine", kind="imap", username="sam.owner@example.invalid", created_by=user)


def test_a_reply_is_suggested_for_the_case_its_thread_is_in(client, me):
    first = add_mail(client, eml("Claim 41 update", ADJUSTER, message_id="<claim41@insurer.example.invalid>"))
    file_in(client, first, "C3")
    reply = add_mail(client, eml("Re: Claim 41 update", ADJUSTER, in_reply_to="<claim41@insurer.example.invalid>"))

    by_case, ranked = hints(client, reply)
    assert ranked[0]["proceeding"] == "C3" and ranked[0]["matched"] == 1
    reasons = by_case["C3"]["reasons"]
    assert reasons[0] == "1 other email in the same thread is in this case."
    assert "1 email with riley@insurer.example.invalid is in this case." in reasons
    assert not any("sam.owner" in r for s in ranked for r in s["reasons"]), "the user's own address tells nothing"

    file_in(client, reply, "C3")
    by_case, _ = hints(client, reply)
    assert "C3" not in by_case, "a case the item is already in is not suggested"


def test_the_court_file_number_in_the_subject_points_to_its_case(client, me):
    acq = add_mail(client, eml("Hearing notice, court file S-DEMO-0002", STRANGER))
    _, ranked = hints(client, acq)
    assert ranked[0]["proceeding"] == "C2"
    assert ranked[0]["reasons"] == ["It mentions court file S-DEMO-0002, this case's file number."]


def test_a_named_party_on_the_email_points_to_their_case(client, me):
    acq = add_mail(client, eml("Owners' meeting", "Harbourview Office <office@harbourview.example.invalid>"))
    party = Party.objects.get(name="Harbourview Owners' Association")
    CorrespondenceParticipant.objects.filter(
        correspondence__evidence_item__acquisitions=acq, address="office@harbourview.example.invalid",
    ).update(party=party)
    by_case, ranked = hints(client, acq)
    assert ranked[0]["proceeding"] == "C3"
    assert by_case["C3"]["reasons"] == ["Harbourview Owners' Association is a party in this case (defendant)."]


def test_an_address_found_in_every_case_with_mail_is_ignored_and_no_match_gives_nothing(client, me):
    one = add_mail(client, eml("Note one", STRANGER))
    two = add_mail(client, eml("Note two", STRANGER))
    file_in(client, one, "C1")
    file_in(client, two, "C2")
    new = add_mail(client, eml("Note three", STRANGER))
    assert hints(client, new)[1] == []

    alone = add_mail(client, eml("Unrelated", "Nobody <nobody@example.invalid>"))
    assert hints(client, alone)[1] == []


def test_several_items_rank_the_case_most_of_them_match(client, me):
    first = add_mail(client, eml("Policy renewal", ADJUSTER, message_id="<renew@insurer.example.invalid>"))
    file_in(client, first, "C1")
    a = add_mail(client, eml("Re: Policy renewal", ADJUSTER, in_reply_to="<renew@insurer.example.invalid>"))
    b = add_mail(client, eml("Hearing, file S-DEMO-0002", STRANGER))
    c = add_mail(client, eml("Another from Riley", ADJUSTER))
    _, ranked = hints(client, a, b, c)
    assert [(s["proceeding"], s["matched"]) for s in ranked] == [("C1", 2), ("C2", 1)]


def test_bad_or_unknown_ids_are_refused(client, me):
    assert client.get("/api/inbox/case-hints", {"ids": "x"}).status_code == 400
    assert client.get("/api/inbox/case-hints").status_code == 400
    assert client.get("/api/inbox/case-hints", {"ids": "999999"}).status_code == 404


def test_without_a_mail_account_an_address_on_most_mail_counts_as_the_users_own(client):
    filed = add_mail(client, eml("Site visit", ADJUSTER))
    file_in(client, filed, "C1")
    for n in range(5):
        add_mail(client, eml(f"Note {n}", f"Person {n} <p{n}@example.invalid>"))
    new = add_mail(client, eml("Something new", STRANGER))
    assert hints(client, new)[1] == [], "the user's own address (on every email) is no clue"


def test_a_file_is_suggested_for_the_case_other_files_from_its_import_went_to(client, me):
    from caseorg_core.correspondence.fixtures import png

    r = client.post("/api/inbox/import", {
        "files": [SimpleUploadedFile("site-1.png", png("site one")), SimpleUploadedFile("site-2.png", png("site two"))],
        "request_id": uuid.uuid4().hex,
    }, format="multipart")
    assert r.status_code in (200, 201), r.content
    one, two = (row["acquisition_id"] for row in r.json()["results"])
    file_in(client, one, "C2")
    _, ranked = hints(client, two)
    assert ranked == [{"proceeding": "C2", "matched": 1,
                       "reasons": ["1 other file from the same import is in this case."]}]


def test_the_number_of_queries_does_not_grow_with_the_selection(client, me):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    first = add_mail(client, eml("Thread start", ADJUSTER, message_id="<start@insurer.example.invalid>"))
    file_in(client, first, "C3")
    ids = [add_mail(client, eml(f"Re: Thread start {n}", ADJUSTER, in_reply_to="<start@insurer.example.invalid>"))
           for n in range(6)]

    def queries(chosen):
        with CaptureQueriesContext(connection) as ctx:
            hints(client, *chosen)
        return len(ctx.captured_queries)

    assert queries(ids) == queries(ids[:2])
