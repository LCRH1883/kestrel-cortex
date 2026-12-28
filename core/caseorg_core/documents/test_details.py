"""Evidence details (CF3): API and scope, derived email values, file-property suggestions, bulk edit and Undo."""

import io
from datetime import datetime, timezone

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures, item_columns
from caseorg_core.documents.models import EvidenceDetails, EvidenceItem
from caseorg_core.documents.tests import client, upload  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db(transaction=True)


def _pdf_with_author(author="Synthetic Author", text="Synthetic notice"):
    pdf = fixtures._pdf()
    pdf.set_author(author)
    pdf.set_creation_date(datetime(2025, 3, 4, 10, 15, tzinfo=timezone.utc))
    pdf.add_page()
    pdf.text(72, 72, text)
    return bytes(pdf.output())


def _docx_with_author(author="Docx Writer"):
    import docx

    document = docx.Document()
    document.add_paragraph("Synthetic memo")
    document.core_properties.author = author
    document.core_properties.created = datetime(2024, 11, 2, 9, 0)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _item(client, data=None, name="letter.pdf", proceeding="C1"):  # noqa: F811
    res = upload(client, data or fixtures.text_pdf([["Synthetic letter"]]), name=name, proceeding=proceeding)
    assert res.status_code == 201, res.content
    return EvidenceItem.objects.get(label=res.json()["label"])


def test_edit_details_never_changes_the_file(client, isolated_vault):  # noqa: F811
    item = _item(client)
    version = item.versions.get()
    sha, size = version.blob.sha256, version.blob.size
    url = f"/api/proceedings/C1/evidence/{item.label}/details"
    res = client.patch(url, {"document_date": "2025-03-01", "date_precision": "month", "document_type": "Letter",
                             "author": "Calder Freight", "recipients": "Ann Example; Bo Example",
                             "document_number": "HML-0001", "memo": "Signed copy"}, format="json")
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["details"]["document_type"] == "Letter"
    assert body["details"]["recipients"] == ["Ann Example", "Bo Example"]
    assert body["details"]["date_precision"] == "month"
    version.blob.refresh_from_db()
    assert (version.blob.sha256, version.blob.size) == (sha, size)
    assert item.versions.count() == 1
    row = client.get("/api/proceedings/C1/evidence").json()[0]
    assert row["details"]["author"] == "Calder Freight" and row["events"] == 0 and row["placeholder"] is False


def test_details_follow_scope(client, isolated_vault):  # noqa: F811
    item = _item(client)
    url = f"/api/proceedings/C2/evidence/{item.label}/details"
    assert client.get(url).status_code == 404
    assert client.patch(url, {"author": "Nobody"}, format="json").status_code == 404
    assert not EvidenceDetails.objects.exists()
    res = client.post("/api/proceedings/C2/evidence-details",
                      {"labels": [item.label], "changes": {"author": "Nobody"}}, format="json")
    assert res.json()["missing"] == [item.label]
    assert not EvidenceDetails.objects.exists()


def test_bad_values_are_refused(client, isolated_vault):  # noqa: F811
    item = _item(client)
    url = f"/api/proceedings/C1/evidence/{item.label}/details"
    assert client.patch(url, {"document_date": "4 March"}, format="json").status_code == 400
    assert client.patch(url, {"date_precision": "week"}, format="json").status_code == 400
    assert client.patch(url, {"colour": "red"}, format="json").status_code == 400


def test_pdf_properties_are_suggested_not_filled(client, isolated_vault):  # noqa: F811
    item = _item(client, _pdf_with_author())
    url = f"/api/proceedings/C1/evidence/{item.label}/details"
    body = client.get(url).json()
    assert body["details"]["author"] == ""  # nothing filled in
    suggestion = body["suggestion"]
    assert suggestion["values"] == {"author": "Synthetic Author", "document_date": "2025-03-04",
                                    "date_precision": "day"}
    # Accepting is an ordinary save; the suggestion then has nothing new to offer.
    body = client.patch(url, suggestion["values"], format="json").json()
    assert body["details"]["author"] == "Synthetic Author" and body["suggestion"] is None


def test_docx_properties_and_dismiss(client, isolated_vault):  # noqa: F811
    item = _item(client, _docx_with_author(), name="memo.docx")
    url = f"/api/proceedings/C1/evidence/{item.label}/details"
    suggestion = client.get(url).json()["suggestion"]
    assert suggestion["values"]["author"] == "Docx Writer"
    assert suggestion["values"]["document_date"] == "2024-11-02"
    res = client.post(f"{url}/dismiss", {"fingerprint": suggestion["fingerprint"]}, format="json")
    assert res.json()["suggestion"] is None
    assert client.get(url).json()["suggestion"] is None
    assert EvidenceDetails.objects.get(evidence_item=item).author == ""


def test_bulk_preview_apply_and_undo(client, isolated_vault):  # noqa: F811
    a = _item(client, fixtures.text_pdf([["First synthetic"]]))
    b = _item(client, fixtures.text_pdf([["Second synthetic"]]), name="b.pdf")
    client.patch(f"/api/proceedings/C1/evidence/{b.label}/details", {"document_type": "Invoice"}, format="json")
    url = "/api/proceedings/C1/evidence-details"
    payload = {"labels": [a.label, b.label, "EV-9999"], "changes": {"document_type": "Contract"}}

    preview = client.post(url, {**payload, "preview": True}, format="json").json()
    assert preview["changed"] == sorted([a.label, b.label]) and preview["missing"] == ["EV-9999"]
    assert not EvidenceDetails.objects.filter(evidence_item=a).exists()

    done = client.post(url, payload, format="json").json()
    assert done["before"] == {a.label: {"document_type": ""}, b.label: {"document_type": "Invoice"}}
    assert EvidenceDetails.objects.get(evidence_item=a).document_type == "Contract"

    undone = client.post(url, {"restore": done["before"]}, format="json").json()
    assert sorted(undone["changed"]) == sorted([a.label, b.label])
    assert EvidenceDetails.objects.get(evidence_item=a).document_type == ""
    assert EvidenceDetails.objects.get(evidence_item=b).document_type == "Invoice"


def test_email_details_come_from_the_email_record(client, isolated_vault):  # noqa: F811
    from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant

    item = _item(client)
    mail = Correspondence.objects.create(
        evidence_item=item, subject="Synthetic", sent_at=datetime(2025, 3, 4, 9, 0, tzinfo=timezone.utc),
        custodian="Harbourline",
    )
    CorrespondenceParticipant.objects.create(correspondence=mail, role="from", display_name="Maria Example")
    CorrespondenceParticipant.objects.create(correspondence=mail, role="to", display_name="Dev Example")
    url = f"/api/proceedings/C1/evidence/{item.label}/details"
    body = client.get(url).json()
    assert body["derived_from"] == "email"
    assert body["details"]["author"] == "Maria Example"
    assert body["details"]["recipients"] == ["Dev Example"]
    assert body["details"]["document_date"] == "2025-03-04"
    assert body["details"]["custodian"] == "Harbourline"
    assert client.patch(url, {"author": "Someone else"}, format="json").status_code == 400
    # Other fields stay editable; nothing is copied from the email into stored details.
    assert client.patch(url, {"document_type": "Email"}, format="json").status_code == 200
    assert EvidenceDetails.objects.get(evidence_item=item).author == ""


def test_exhibit_column_comes_from_a_registered_provider(client, isolated_vault):  # noqa: F811
    item = _item(client)
    item_columns.register("test_exhibit", lambda proceeding, items: {i.pk: {"exhibit": "Ex. 4"} for i in items})
    item_columns.register("test_broken", lambda proceeding, items: 1 / 0)
    try:
        row = client.get("/api/proceedings/C1/evidence").json()[0]
        assert row["exhibit"] == "Ex. 4"
        assert client.get(f"/api/proceedings/C1/evidence/{item.label}/details").json()["exhibit"] == "Ex. 4"
    finally:
        item_columns.unregister("test_exhibit")
        item_columns.unregister("test_broken")


def test_event_count_counts_events_citing_the_item(client, isolated_vault):  # noqa: F811
    from caseorg_core.chronology.models import Event, EventAccount, EventLink
    from caseorg_core.citations.models import Anchor
    from caseorg_core.documents.tests import run_pending_jobs

    item = _item(client)
    run_pending_jobs()
    version = item.versions.get()
    c1 = Proceeding.objects.get(code="C1")
    anchor = Anchor.objects.create(version=version, run=version.extraction_runs.first(), kind=Anchor.Kind.PAGES,
                                   page_start=1, page_end=1, quote="Synthetic", created_by=item.created_by)
    for title in ("First", "Second"):
        event = Event.objects.create(description=title, precision="unknown", created_by=item.created_by)
        EventLink.objects.create(event=event, proceeding=c1)
        EventAccount.objects.create(event=event, anchor=anchor, precision="unknown", created_by=item.created_by)
    row = client.get("/api/proceedings/C1/evidence").json()[0]
    assert row["events"] == 2


def test_document_date_is_stored_on_the_item(client, isolated_vault):  # noqa: F811
    """One document date: the details form, the Files list and production all read EvidenceItem.document_date."""
    import datetime as dt

    item = _item(client)
    url = f"/api/proceedings/C1/evidence/{item.label}/details"
    body = client.patch(url, {"document_date": "2025-03-01", "date_precision": "month"}, format="json").json()
    assert body["details"]["document_date"] == "2025-03-01" and body["details"]["date_precision"] == "month"
    item.refresh_from_db()
    assert item.document_date == dt.date(2025, 3, 1)
    row = client.get("/api/proceedings/C1/evidence").json()[0]
    assert row["document_date"] == "2025-03-01" and row["details"]["document_date"] == "2025-03-01"
    # A date set elsewhere (production) is the same date the details show.
    EvidenceItem.objects.filter(pk=item.pk).update(document_date=dt.date(2024, 7, 9))
    assert client.get(url).json()["details"]["document_date"] == "2024-07-09"
    assert client.patch(url, {"document_date": None}, format="json").json()["details"]["document_date"] is None
    item.refresh_from_db()
    assert item.document_date is None


def test_date_only_change_makes_no_details_row(client, isolated_vault):  # noqa: F811
    item = _item(client)
    client.patch(f"/api/proceedings/C1/evidence/{item.label}/details", {"document_date": "2025-01-02"},
                 format="json")
    assert not EvidenceDetails.objects.filter(evidence_item=item).exists()


def test_item_date_suppresses_the_date_suggestion(client, isolated_vault):  # noqa: F811
    import datetime as dt

    item = _item(client, _pdf_with_author())
    EvidenceItem.objects.filter(pk=item.pk).update(document_date=dt.date(2020, 1, 1))
    suggestion = client.get(f"/api/proceedings/C1/evidence/{item.label}/details").json()["suggestion"]
    assert suggestion["values"] == {"author": "Synthetic Author"}


def test_bulk_date_preview_apply_and_undo_use_the_item(client, isolated_vault):  # noqa: F811
    import datetime as dt

    a = _item(client, fixtures.text_pdf([["First synthetic"]]))
    b = _item(client, fixtures.text_pdf([["Second synthetic"]]), name="b.pdf")
    EvidenceItem.objects.filter(pk=b.pk).update(document_date=dt.date(2023, 5, 6))
    url = "/api/proceedings/C1/evidence-details"
    payload = {"labels": [a.label, b.label], "changes": {"document_date": "2025-03-04"}}
    preview = client.post(url, {**payload, "preview": True}, format="json").json()
    assert preview["before"] == {a.label: {"document_date": None}, b.label: {"document_date": "2023-05-06"}}
    assert EvidenceItem.objects.get(pk=a.pk).document_date is None
    done = client.post(url, payload, format="json").json()
    assert done["before"] == preview["before"]
    assert {i.document_date for i in EvidenceItem.objects.filter(pk__in=[a.pk, b.pk])} == {dt.date(2025, 3, 4)}
    client.post(url, {"restore": done["before"]}, format="json")
    assert EvidenceItem.objects.get(pk=a.pk).document_date is None
    assert EvidenceItem.objects.get(pk=b.pk).document_date == dt.date(2023, 5, 6)
