"""The correspondence inbox: emails and letters (attachments inside their email), Unsorted / Sorted / All, Move to
case (attachments go with the email), Remove from case (they leave with it), and reading a letter before sorting."""

import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures as mail
from caseorg_core.correspondence.services import sorting
from caseorg_core.documents import fixtures, scope
from caseorg_core.documents.models import Acquisition
from caseorg_core.review.models import InboxEntry


def mail_files(client, name, data, **fields):
    r = client.post("/api/imports/mail-files", {"files": [SimpleUploadedFile(name, data)],
                                                "request_ids": [uuid.uuid4().hex], **fields}, format="multipart")
    assert r.status_code == 200, r.content
    return r.json()["results"][0]


def inbox(client, **query):
    r = client.get("/api/inbox", {"correspondence": "1", **query})
    assert r.status_code == 200, r.content
    return r.json()


def rows_by_label(body):
    return {row["label"]: row for row in body["results"]}


def parts_of(label):
    acq = Acquisition.objects.select_related("evidence_item").get(evidence_item__label=label)
    return {a.evidence_item.label for a in sorting.with_parts([acq])} - {label}


def visible(code, labels):
    return set(scope.visible_items(Proceeding.objects.get(code=code)).filter(label__in=labels).values_list("label", flat=True))


@pytest.fixture
def sorted_out(client):
    """An email with attachments (one inside a forwarded message) and a PDF letter, both in no case yet."""
    before = inbox(client)["sort_counts"]
    email = mail_files(client, "invoices.eml", mail.email_d())["label"]
    letter = mail_files(client, "2026-01-21 Ltr.pdf", fixtures.text_pdf([["Dear Ms Lee,", "Our reply."]]))["label"]
    return before, email, letter


@pytest.mark.django_db
def test_the_inbox_lists_emails_and_letters_with_attachments_inside_their_email(client, sorted_out):
    before, email, letter = sorted_out
    parts = parts_of(email)
    assert len(parts) >= 3  # two attachments and the forwarded message (and what it carries)
    body = inbox(client, no_case="1")
    listed = rows_by_label(body)
    assert email in listed and letter in listed
    assert not parts & set(listed), "attachments are listed inside their email, not as rows"
    assert listed[email]["has_attachments"]
    assert list(rows_by_label(inbox(client, item_id=listed[email]["id"]))) == [email]
    assert inbox(client, sorted="1", item_id=listed[email]["id"])["results"] == []
    counts = body["sort_counts"]
    assert counts["unsorted"] == before["unsorted"] + 2 and counts["all"] == before["all"] + 2
    assert counts["sorted"] == before["sorted"]


@pytest.mark.django_db
def test_move_to_case_takes_the_attachments_and_remove_brings_them_back(client, sorted_out):
    _before, email, _letter = sorted_out
    parts = parts_of(email)
    row = rows_by_label(inbox(client, no_case="1"))[email]

    moved = client.post("/api/inbox/bulk", {"ids": [row["id"]], "action": "assign", "proceedings": ["C1", "C2"]},
                        format="json")
    assert moved.status_code == 200, moved.content
    for code in ("C1", "C2"):
        assert visible(code, {email, *parts}) == {email, *parts}, f"the attachments went to {code} with the email"
    assert email in rows_by_label(inbox(client, sorted="1"))
    assert email not in rows_by_label(inbox(client, no_case="1"))
    case_rows = client.get("/api/proceedings/C1/correspondence").json()["results"]
    assert email in {r["label"] for r in case_rows}

    # Remove from one case: it stays in the other, with its attachments.
    r = client.post(f"/api/proceedings/C1/evidence/{email}/move", {"to": "inbox", "reason": "Removed from this case"},
                    format="json")
    assert r.status_code == 200, r.content
    assert visible("C1", {email, *parts}) == set()
    assert visible("C2", {email, *parts}) == {email, *parts}
    assert email in rows_by_label(inbox(client, sorted="1"))

    # Remove from the last case: back to Unsorted, attachments too.
    r = client.post(f"/api/proceedings/C2/evidence/{email}/move", {"to": "inbox", "reason": "Removed from this case"},
                    format="json")
    assert r.status_code == 200, r.content
    assert visible("C2", {email, *parts}) == set()
    assert email in rows_by_label(inbox(client, no_case="1"))
    for label in {email, *parts}:
        entries = list(InboxEntry.objects.filter(acquisition__evidence_item__label=label))
        assert len(entries) == 2
        assert all(entry.intake_status == InboxEntry.Status.UNREVIEWED for entry in entries)


@pytest.mark.django_db
def test_moving_an_email_to_another_case_takes_its_attachments(client, sorted_out):
    _before, email, _letter = sorted_out
    parts = parts_of(email)
    row = rows_by_label(inbox(client, no_case="1"))[email]
    client.post("/api/inbox/bulk", {"ids": [row["id"]], "action": "assign", "proceedings": ["C1"]}, format="json")
    r = client.post(f"/api/proceedings/C1/evidence/{email}/move", {"to": "C3", "reason": "Wrong case"}, format="json")
    assert r.status_code == 200, r.content
    assert visible("C1", {email, *parts}) == set()
    assert visible("C3", {email, *parts}) == {email, *parts}


@pytest.mark.django_db
def test_a_letter_can_be_read_in_the_inbox_before_it_is_sorted(client, sorted_out):
    _before, _email, letter = sorted_out
    row = rows_by_label(inbox(client, no_case="1"))[letter]
    assert row["kind"] == "pdf"
    r = client.get(f"/api/correspondence/inbox-messages/{row['id']}/file")
    assert r.status_code == 200
    assert r["Content-Type"].startswith("application/pdf") and "inline" in r["Content-Disposition"]
    assert "attachment" in client.get(f"/api/correspondence/inbox-messages/{row['id']}/file?download=1")[
        "Content-Disposition"]


@pytest.mark.django_db
def test_assign_warns_that_the_attachments_go_with_the_email(client, sorted_out):
    from caseorg_core.review import services

    _before, email, _letter = sorted_out
    acq = Acquisition.objects.get(evidence_item__label=email)
    warnings = " ".join(services.assign_warnings(acq, Proceeding.objects.get(code="C1")))
    assert "go with it" in warnings
