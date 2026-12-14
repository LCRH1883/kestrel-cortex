from fpdf import FPDF

from caseorg_core.cases.models import Party
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .document_models import TransactionDecision
from .mention_models import MentionDecision
from .reconciliation_models import PaymentAllocation, ReviewedInvoice
from .test_transactions_api import URL as LEDGER, accepted, csv_rows, export

URL = "/api/proceedings/C1/intelligence/reconciliation"


def invoice_anchor(user, reference="INV-201", amount="120.00"):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.text(20, 30, f"Invoice {reference}. Payable CAD {amount}.")
    version = ingest(user, bytes(pdf.output()), f"{reference}.pdf")
    run = process(version)
    block = run.blocks.get(page=1)
    return create_text_anchor(version=version, user=user, run=run,
                              segments=[Segment(page=1, end=len(block.text))])


def payment(user, client, name, amount, *, direction="debit", description="Payment INV-201", day="2026-05-04"):
    payload = f'Date,Description,Debit,Credit,Balance\n{day},"{description}",{amount if direction == "debit" else ""},{amount if direction == "credit" else ""},300.00\n'.encode()
    version = accepted(user, client, payload, name, date=day, amount=amount, currency="CAD", direction=direction,
                       description=description, account="Synthetic operating", column=2 if direction == "debit" else 3)
    return TransactionDecision.objects.get(anchor__version=version)


def reviewed_invoice(user, client, reference, amount):
    anchor = invoice_anchor(user, reference, amount)
    response = client.post(URL, {"anchor": anchor.pk, "reference": reference, "date": "2026-05-01",
                                 "currency": "CAD", "amount": amount, "direction": "debit", "confirmed": True},
                           format="json")
    assert response.status_code == 201, response.content
    return f"{URL}/{response.json()['id']}"


def preview(client, path, *entries):
    return client.post(f"{path}/preview", {"entries": entries}, format="json")


def confirm(client, path, token, *, confirmed=True):
    return client.post(path, {"preview": token, "confirmed": confirmed}, format="json")


def allocate(client, path, *entries):
    response = preview(client, path, *entries)
    if response.status_code != 200:
        return response
    return confirm(client, path, response.json()["preview"])


def test_equal_payments_split_and_refund_require_distinct_explicit_decisions(user, client):
    source = invoice_anchor(user)
    payload = {"anchor": source.pk, "reference": "INV-201", "date": "2026-05-01", "amount": "120",
               "currency": "CAD", "direction": "debit", "confirmed": False}
    assert client.post(URL, payload, format="json").status_code == 400
    response = client.post(URL, {**payload, "confirmed": True}, format="json")
    assert response.status_code == 201, response.content
    detail = f"{URL}/{response.json()['id']}"
    first = payment(user, client, "first.csv", "60")
    twin = payment(user, client, "twin.csv", "60", description="Same amount, different transfer")
    second = payment(user, client, "second.csv", "60", day="2026-05-05")
    refund = payment(user, client, "refund.csv", "15", direction="credit", day="2026-05-06")
    info = client.get(detail).json()
    assert [(row["id"], row["possible_duplicate"]) for row in info["candidates"]] == [(first.pk, True), (second.pk, False)]
    assert info["unallocated"] == "120.0000" and not info["history"]

    pair = [{"payment": row.pk, "amount": "60"} for row in (first, second)]
    assert client.post(detail, {"entries": pair, "confirmed": True}, format="json").status_code == 400
    refused = preview(client, detail, *pair, {"payment": twin.pk, "amount": "60"})
    assert refused.status_code == 409 and not PaymentAllocation.objects.exists()
    reviewed = preview(client, detail, *pair)
    assert reviewed.status_code == 200, reviewed.content
    proposal = reviewed.json()
    assert proposal["invoice"]["anchor"] == source.pk
    assert (proposal["before"], proposal["after"]) == ("120.0000", "0.0000")
    assert [(row["payment"]["id"], row["after"]) for row in proposal["entries"]] == [
        (first.pk, "0.0000"), (second.pk, "0.0000"),
    ]
    assert confirm(client, detail, proposal["preview"], confirmed=False).status_code == 400
    assert not PaymentAllocation.objects.exists()
    response = confirm(client, detail, proposal["preview"])
    assert response.status_code == 201, response.content
    original = response.json()["allocations"][0]
    assert client.get(detail).json()["unallocated"] == "0.0000"
    assert preview(client, detail, {"payment": refund.pk, "amount": "15"}).status_code == 409
    reviewed = preview(client, detail, {"payment": refund.pk, "amount": "15", "refund_of": original})
    assert reviewed.status_code == 200, reviewed.content
    proposal = reviewed.json()
    assert (proposal["before"], proposal["after"]) == ("0.0000", "15.0000")
    [refund_row] = proposal["entries"]
    assert (refund_row["payment"]["id"], refund_row["original_payment"]["id"]) == (refund.pk, first.pk)
    response = confirm(client, detail, proposal["preview"])
    assert response.status_code == 201, response.content
    reversal, = response.json()["allocations"]
    assert client.get(detail).json()["unallocated"] == "15.0000"
    assert not PaymentAllocation.objects.filter(payment=twin).exists()
    assert client.post(f"{detail}/{original}/undo", {"confirmed": True}, format="json").status_code == 409
    assert client.post(f"{detail}/{reversal}/undo", {"confirmed": True}, format="json").status_code == 204
    info = client.get(detail).json()
    assert info["unallocated"] == "0.0000"
    assert next(item for item in info["history"] if item["id"] == reversal)["undone_at"]
    reviewed = client.get(detail, {"payment": [first.pk, twin.pk]}).json()
    assert {row["id"]: row["unallocated"] for row in reviewed["selected"]} == {
        first.pk: "0.0000", twin.pk: "60.0000",
    }

    UseGrant.objects.filter(proceeding=first.proceeding, acquisition__evidence_item=first.anchor.version.evidence_item
                            ).update(status="revoked")
    denied = client.get(detail)
    assert denied.status_code == 409 and "first.csv" not in denied.content.decode()
    assert client.post(f"{detail}/{original}/undo", {"confirmed": True}, format="json").status_code == 404
    assert client.get(detail.replace("C1", "C2")).status_code == 404
    assert ReviewedInvoice.objects.count() == 1


def test_filtered_csv_uses_same_date_account_amount_and_reviewed_person(user, client):
    first = payment(user, client, "selected.csv", "125.75", description="Transfer for Ada Example")
    payment(user, client, "wrong-date.csv", "125.75", day="2026-05-05")
    person = Party.objects.create(name="Ada Example", kind=Party.Kind.PERSON)
    a = first.anchor
    # Use a reviewed mention with the same pinned position. Changing the matched block must not select the row.
    anchor = Anchor.objects.create(version=a.version, run=a.run, kind=Anchor.Kind.TEXT, quote=a.quote,
                                   quote_sha256=a.quote_sha256, segments=a.segments, created_by=user)
    MentionDecision.objects.create(
        proceeding=first.proceeding, anchor=anchor, fingerprint="reviewed-person", kind=MentionDecision.Kind.NAME,
        outcome=MentionDecision.Outcome.LINKED, party=person, actor=user,
    )
    filters = {"from_date": "2026-05-04", "to_date": "2026-05-04", "account": "synthetic OPERATING",
               "amount": "125.750", "person": person.pk}
    response = client.get(LEDGER, filters)
    assert response.status_code == 200, response.content
    assert [row["id"] for row in response.json()["rows"]] == [first.pk]
    rows = csv_rows(export(client, response.json()))
    assert len(rows) == 1 and rows[0]["description"] == "Transfer for Ada Example"
    anchor.segments = [{**anchor.segments[0], "block_id": anchor.segments[0]["block_id"] + 1}]
    anchor.save(update_fields=["segments"])
    assert export(client, response.json()).status_code == 409


def test_one_payment_can_be_split_without_using_more_than_its_accepted_amount(user, client):
    first = reviewed_invoice(user, client, "INV-201", "60")
    second = reviewed_invoice(user, client, "INV-202", "50")
    transfer = payment(user, client, "combined.csv", "75")

    assert allocate(client, first, {"payment": transfer.pk, "amount": "60"}).status_code == 201
    assert preview(client, second, {"payment": transfer.pk, "amount": "15.0001"}).status_code == 409
    assert allocate(client, second, {"payment": transfer.pk, "amount": "15"}).status_code == 201
    assert client.get(second).json()["unallocated"] == "35.0000"
    assert PaymentAllocation.objects.filter(payment=transfer, undone_at__isnull=True).count() == 2


def test_confirmation_refuses_changed_balances_even_when_amount_still_fits(user, client):
    target = reviewed_invoice(user, client, "INV-201", "120")
    another = reviewed_invoice(user, client, "INV-202", "50")
    transfer = payment(user, client, "combined.csv", "75")
    entry = {"payment": transfer.pk, "amount": "20"}
    response = preview(client, target, entry)
    assert response.status_code == 200, response.content
    token = response.json()["preview"]
    assert confirm(client, another, token).status_code == 404
    assert confirm(client, target, "not-a-valid-token").status_code == 409

    assert allocate(client, another, {"payment": transfer.pk, "amount": "10"}).status_code == 201
    assert confirm(client, target, token).status_code == 409
    assert not ReviewedInvoice.objects.get(reference="INV-201").allocations.exists()
    response = preview(client, target, entry)
    assert response.status_code == 200, response.content
    [row] = response.json()["entries"]
    assert (row["before"], row["after"]) == ("65.0000", "45.0000")

    UseGrant.objects.filter(proceeding=transfer.proceeding, acquisition__blob_id=transfer.anchor.version.blob_id,
                            acquisition__evidence_item=transfer.anchor.version.evidence_item).update(status="revoked")
    assert confirm(client, target, response.json()["preview"]).status_code == 404
    assert PaymentAllocation.objects.count() == 1


def test_unavailable_optional_allocation_does_not_hide_unrelated_invoice_or_guess_residual(user, client):
    target = reviewed_invoice(user, client, "INV-201", "120")
    another = reviewed_invoice(user, client, "INV-202", "50")
    transfer = payment(user, client, "combined.csv", "75")
    other = payment(user, client, "visible.csv", "30")
    assert allocate(client, another, {"payment": transfer.pk, "amount": "10"}).status_code == 201
    assert {row["id"] for row in client.get(target).json()["candidates"]} == {transfer.pk, other.pk}
    hidden = ReviewedInvoice.objects.get(reference="INV-202")
    UseGrant.objects.filter(proceeding=hidden.proceeding, acquisition__evidence_item=hidden.anchor.version.evidence_item
                            ).update(status="revoked")
    response = client.get(target)
    assert response.status_code == 200, response.content
    info = response.json()
    assert info["unallocated"] == "120.0000" and not info["history"]
    assert info["candidates_limited"] and [row["id"] for row in info["candidates"]] == [other.pk]
    assert "INV-202" not in response.content.decode()
    assert client.get(target, {"payment": transfer.pk}).status_code == 409
    assert preview(client, target, {"payment": transfer.pk, "amount": "10"}).status_code == 409
    assert PaymentAllocation.objects.count() == 1
