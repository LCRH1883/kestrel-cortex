"""Unverified identifiers are read only from a completed, permitted scan."""

import io

from rest_framework.test import APIClient

from caseorg_core.cases.models import PartyIdentifier, Proceeding
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.extraction import jobs as extraction_jobs
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401

from .mention_models import MentionDecision
from .test_document_jobs import CSV, start
from .test_mention_jobs import finish, member, people, scan  # noqa: F401


def test_identifier_preview_is_scoped_paginated_and_read_only(user, client):
    version = ingest(user, b"Email: alex@example.test\n\nPhone: 604-555-0123\n\nInvoice no. A-123\n\n"
                     b"Address: 123 Example Street\n\nAmount: CAD 1,234.50\n", "ids.md")
    process(version)
    url, items = scan(client, version)
    finish(items)
    item = items.get()
    path = f"{url}/mentions/identifiers"
    after = 0
    candidates = []
    seen_orders = []
    while True:
        response = client.get(path, {"source": item.pk, "after": after})
        assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
        data = response.json()
        if data["block"]:
            seen_orders.append(data["block"]["order"])
            block = item.run.blocks.get(order=data["block"]["order"])
            for candidate in data["candidates"]:
                assert block.text[candidate["start"]:candidate["end"]] == candidate["written"]
                assert candidate["snippet"]["text"] == candidate["written"]
            candidates.extend((c["kind"], c["written"]) for c in data["candidates"])
        if data["next"] is None:
            break
        assert data["next"] > after
        after = data["next"]
    assert seen_orders == sorted(set(seen_orders))
    assert candidates == [("email", "alex@example.test"), ("phone", "604-555-0123"), ("invoice", "A-123"),
                          ("address", "123 Example Street"), ("amount", "CAD 1,234.50")]
    assert not MentionDecision.objects.exists()
    assert client.get(path, {"source": item.pk + 100000}).status_code == 404
    assert client.get(path, {"source": item.pk, "after": -1}).status_code == 400
    assert client.get(path, {"source": "not-an-id"}).status_code == 400
    assert client.get(path.replace("/C1/", "/C2/"), {"source": item.pk}).status_code == 404
    assert APIClient().get(path, {"source": item.pk}).status_code in (401, 403)
    UseGrant.objects.filter(proceeding__code="C1", acquisition__blob=version.blob).update(status="revoked")
    assert client.get(path, {"source": item.pk}).status_code == 404


def test_identifier_preview_refuses_unfinished_jobs(user, client):
    version = ingest(user, b"alex@example.test\n", "unfinished.md")
    process(version)
    url, items = scan(client, version)
    assert client.get(f"{url}/mentions/identifiers", {"source": items.get().pk}).status_code == 404

    sheet = ingest(user, CSV, "preview statement.csv")
    process(sheet)
    statements, statement_items = start(client, sheet)
    finish(statement_items)
    assert client.get(f"{statements}/mentions/identifiers", {"source": statement_items.get().pk}).status_code == 404


def test_identifier_preview_refuses_unlocatable_or_excessive_blocks(user, client, monkeypatch):
    from caseorg_core.ai.services import identifier_candidates

    version = ingest(user, b"a@example.test b@example.test\n", "limited.md")
    process(version)
    url, items = scan(client, version)
    finish(items)
    item = items.get()
    path = f"{url}/mentions/identifiers"
    monkeypatch.setattr(identifier_candidates, "MAX_RESULTS", 1)
    limited = client.get(path, {"source": item.pk}).json()
    assert limited["refused"] == "too_many" and limited["candidates"] == []
    item.run.blocks.filter(order=limited["block"]["order"]).update(block_key="")
    unlocatable = client.get(path, {"source": item.pk}).json()
    assert unlocatable["refused"] == "no_locator" and unlocatable["candidates"] == []


def test_email_roles_use_scoped_structured_headers_and_unique_verified_addresses(user, client, people):
    alex, jordan, seoyeon = people
    outside = member("Outside Person", code="C2")
    for party, address, verified in [
        (alex, "alex@example.invalid", True), (jordan, "jordan@example.invalid", True),
        (seoyeon, "shared@example.invalid", True), (jordan, "shared@example.invalid", True),
        (seoyeon, "unverified@example.invalid", False), (seoyeon, "body@example.invalid", True),
        (outside, "outside@example.invalid", True),
    ]:
        PartyIdentifier.objects.create(party=party, kind=PartyIdentifier.Kind.EMAIL, value=address, verified=verified)
    raw = (b"From: Jordan Kim <Alex@example.invalid>\r\n"
           b"To: Alex Kim <jordan@example.invalid>, <shared@example.invalid>, <outside@example.invalid>\r\n"
           b"Cc: <unverified@example.invalid>\r\nReply-To: <body@example.invalid>\r\nSubject: Synthetic visit\r\n"
           b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
           b"Jordan Kim called on 03/04/2025.\r\n\r\nFrom: body@example.invalid\r\n")
    outcome = import_mail_file(
        user=user, stream=io.BytesIO(raw), filename="participants.eml", request_id="m3-participant-headers",
        options=MailOptions(proceeding=Proceeding.objects.get(code="C1"), synthetic=True, in_evidence=True),
    )
    original = EvidenceItem.objects.get(label=outcome.label)
    version = original.versions.get()
    copy = EvidenceItem.objects.get(copied_from=original, area="").versions.get()
    # This copy queues extraction on commit, which pytest's wrapping transaction does not run.
    assert extraction_jobs.run_extraction(extraction_jobs.queue_extraction(copy).pk) == "ready"
    url, items = scan(client, version, copy)
    finish(items)
    assert {item.state for item in items} == {"completed"}

    def participants(job_url, item_id):
        response = client.get(f"{job_url}/mentions/identifiers", {"source": item_id})
        assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
        return response.json()["participants"]

    expected = {"matches": [
        {"header": "from", "address": "Alex@example.invalid", "person": {"id": alex.pk, "name": alex.name}},
        {"header": "to", "address": "jordan@example.invalid", "person": {"id": jordan.pk, "name": jordan.name}},
    ], "limited": False}
    assert participants(url, items.get(version=version).pk) == expected
    assert participants(url, items.get(version=copy).pk) == expected
    mentioned = client.get(f"{url}/mentions", {"kind": "name", "status": "all"}).json()["rows"]
    assert mentioned and {row["role"] for row in mentioned} == {"mentioned"}
    assert not MentionDecision.objects.exists()

    copy_url, copy_items = scan(client, copy)
    finish(copy_items)
    UseGrant.objects.filter(proceeding__code="C1", acquisition__evidence_item=original).update(status="revoked")
    assert client.get(f"{url}/mentions/identifiers", {"source": items.get(version=version).pk}).status_code == 404
    assert participants(copy_url, copy_items.get().pk) == expected  # The visible copy has its own parsed headers.
    UseGrant.objects.filter(proceeding__code="C1", acquisition__evidence_item=copy.evidence_item).update(status="revoked")
    assert client.get(f"{copy_url}/mentions/identifiers", {"source": copy_items.get().pk}).status_code == 404
