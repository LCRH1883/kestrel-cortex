"""Correspondence is never evidence, whichever way it comes in; evidence is made only by an explicit copy.

One test per way in. If any of these fails, correspondence is being filed as evidence again.
"""

import io
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.correspondence import fixtures as mail
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.correspondence.services import refile
from caseorg_core.documents import fixtures, numbering
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.cases.models import Proceeding


def letter_pdf() -> bytes:
    return fixtures.text_pdf([["Dear Ms Lee,", "Please find our response enclosed."]])


def rid() -> str:
    return uuid.uuid4().hex


def evidence_labels(client, code="C1") -> set[str]:
    r = client.get(f"/api/proceedings/{code}/evidence")
    assert r.status_code == 200, r.content
    return {row["label"] for row in r.json()}


def correspondence_labels(client, code="C1") -> dict[str, str]:
    r = client.get(f"/api/proceedings/{code}/correspondence")
    assert r.status_code == 200, r.content
    return {row["label"]: row["type"] for row in r.json()["results"]}


def mail_files(client, name, data, **fields):
    files = [SimpleUploadedFile(name, data)]
    return client.post("/api/imports/mail-files", {"files": files, "request_ids": [rid()], **fields}, format="multipart")


def assert_letter_in_correspondence(client, label, code="C1"):
    item = EvidenceItem.objects.get(label=label)
    assert item.area == "correspondence", f"{label} was filed as {item.area or 'evidence'}"
    assert Correspondence.objects.get(evidence_item=item).type == Correspondence.Type.LETTER
    assert correspondence_labels(client, code).get(label) == "letter"
    assert label not in evidence_labels(client, code)


@pytest.mark.django_db
def test_letter_imported_into_case_correspondence_is_a_letter_not_evidence(client):
    r = mail_files(client, "2026-01-21 Ltr to L. Halpin.pdf", letter_pdf(), proceeding="C1")
    assert r.status_code == 200, r.content
    out = r.json()["results"][0]
    assert out["label"].startswith("COR-") and "evidence" not in out["parse_message"].lower()
    assert_letter_in_correspondence(client, out["label"])


@pytest.mark.django_db
def test_letter_imported_into_the_correspondence_inbox_is_in_no_case(client):
    r = mail_files(client, "letter.pdf", letter_pdf(), proceeding="")
    label = r.json()["results"][0]["label"]
    item = EvidenceItem.objects.get(label=label)
    assert item.area == "correspondence" and not item.cases.exists()
    assert Correspondence.objects.get(evidence_item=item).type == Correspondence.Type.LETTER


@pytest.mark.django_db
def test_import_as_evidence_keeps_the_original_and_adds_a_copy(client):
    for name, data in (("message.eml", mail.email_a()), ("letter.pdf", letter_pdf())):
        r = mail_files(client, name, data, proceeding="C1", destination="evidence")
        label = r.json()["results"][0]["label"]
        assert EvidenceItem.objects.get(label=label).area == "correspondence"
        copy = EvidenceItem.objects.get(copied_from__label=label)
        assert copy.area == "" and copy.label.startswith("EV-")


@pytest.mark.django_db
def test_header_import_of_an_email_is_correspondence(client):
    r = client.post("/api/imports", {"file": SimpleUploadedFile("message.eml", mail.email_a()), "proceeding": "C1",
                                      "request_id": rid()}, format="multipart")
    assert r.status_code == 201, r.content
    assert EvidenceItem.objects.get(label=r.json()["label"]).area == "correspondence"
    assert r.json()["label"] not in evidence_labels(client)


@pytest.mark.django_db
@pytest.mark.parametrize("proceeding", ["C1", "inbox"])
def test_header_import_filed_as_correspondence_is_a_letter(client, proceeding):
    r = client.post("/api/imports", {"file": SimpleUploadedFile("letter.pdf", letter_pdf()), "proceeding": proceeding,
                                      "request_id": rid(), "placed_in": "correspondence"}, format="multipart")
    assert r.status_code == 201, r.content
    label = r.json()["label"]
    if proceeding == "C1":
        assert_letter_in_correspondence(client, label)
    else:
        assert EvidenceItem.objects.get(label=label).area == "correspondence"


@pytest.mark.django_db
def test_header_import_filed_as_evidence_is_evidence(client):
    r = client.post("/api/imports", {"file": SimpleUploadedFile("photo-note.pdf", letter_pdf()), "proceeding": "C1",
                                      "request_id": rid()}, format="multipart")
    assert r.status_code == 201, r.content
    assert r.json()["label"] in evidence_labels(client)


@pytest.mark.django_db
def test_inbox_import_files_emails_and_chosen_letters_as_correspondence(client):
    files = [SimpleUploadedFile("message.eml", mail.email_a()), SimpleUploadedFile("letter.pdf", letter_pdf())]
    r = client.post("/api/inbox/import", {"files": files, "request_id": rid(), "placed_in": "correspondence"},
                    format="multipart")
    assert r.status_code == 201, r.content
    for row in r.json()["results"]:
        assert EvidenceItem.objects.get(label=row["label"]).area == "correspondence", row
    # Without the choice, an email is still correspondence.
    r = client.post("/api/inbox/import", {"files": [SimpleUploadedFile("other.eml", mail.email_b())],
                                          "request_id": rid()}, format="multipart")
    assert EvidenceItem.objects.get(label=r.json()["results"][0]["label"]).area == "correspondence"


@pytest.mark.django_db
def test_nothing_is_renumbered_between_evidence_and_correspondence(client, user):
    letter = mail_files(client, "letter.pdf", letter_pdf(), proceeding="C1").json()["results"][0]["label"]
    r = client.patch(f"/api/proceedings/C1/evidence/{letter}/placement", {"placed_in": ""}, format="json")
    assert r.status_code == 400 and "copy" in r.json()["detail"]
    assert EvidenceItem.objects.get(label=letter).area == "correspondence"

    ev = import_file(user=user, stream=io.BytesIO(letter_pdf()), filename="exhibit.pdf",
                     proceeding=Proceeding.objects.get(code="C1"), request_id=rid()).acquisition.evidence_item
    for area in ("correspondence", "court_documents"):
        r = client.patch(f"/api/proceedings/C1/evidence/{ev.label}/placement", {"placed_in": area}, format="json")
        assert r.status_code == 400, area
    ev.refresh_from_db()
    assert ev.area == "" and ev.label.startswith("EV-")


@pytest.mark.django_db
def test_evidence_list_holds_evidence_only(client):
    letter = mail_files(client, "letter.pdf", letter_pdf(), proceeding="C1").json()["results"][0]["label"]
    assert letter not in evidence_labels(client)
    every = {row["label"] for row in client.get("/api/proceedings/C1/evidence?area=all").json()}
    assert letter in every


@pytest.mark.django_db
def test_convert_to_evidence_copies_a_letter(client):
    letter = mail_files(client, "letter.pdf", letter_pdf(), proceeding="C1").json()["results"][0]["label"]
    r = client.post(f"/api/proceedings/C1/evidence/{letter}/mark-as-evidence", {}, format="json")
    assert r.status_code == 201, r.content
    assert r.json()["label"] in evidence_labels(client)
    assert_letter_in_correspondence(client, letter)


@pytest.mark.django_db
def test_refile_repairs_a_letter_numbered_as_evidence(client, user):
    item = import_file(user=user, stream=io.BytesIO(letter_pdf()), filename="Ltr to HYU.pdf",
                       proceeding=Proceeding.objects.get(code="C1"), request_id=rid()).acquisition.evidence_item
    old = item.label
    assert "becomes correspondence" in refile.plan(item)
    refile.refile(item, user=user)
    item.refresh_from_db()
    assert item.label.startswith("COR-") and numbering.resolve(old) == item
    assert_letter_in_correspondence(client, item.label)
