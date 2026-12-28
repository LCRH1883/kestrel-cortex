"""Opt-in qualification of labelled vendor demo exports on the existing intake paths."""

import csv
import io
import json
import os
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from caseorg_core.chats.services import media_index
from caseorg_core.chats.services.parse import load
from caseorg_core.chats.tests import media_samples
from caseorg_core.chats.tests import test_api as chat
from caseorg_core.documents.csv_export import text_cell
from caseorg_core.documents.vault import sha256_of
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .document_models import DocumentJobItem, TransactionDecision
from .services.document_jobs import execute
from .test_document_jobs import BASE
from .test_transactions_api import URL as TRANSACTIONS

MANIFEST_ENV = "CASEORG_VENDOR_DEMO_MANIFEST"
STATEMENT_FIELDS = ("date", "amount", "direction", "currency", "description")


def check_statement(client, user, path, raw, entry):
    version = ingest(user, raw, path.name)
    reading = process(version)
    assert reading.status == "ready", reading.status
    request = {"label": version.evidence_item.label, "version": version.number}
    if "options" in entry:
        request["options"] = entry["options"]
    response = client.post(BASE, {"request_id": str(uuid4()), "sources": [request]}, format="json")
    assert response.status_code == 202
    job = response.json()["id"]
    url = f"{BASE}/{job}"
    execute(DocumentJobItem.objects.get(job_id=job).pk)
    assert client.get(url).json()["state"] == "completed"
    rows = []
    cursor = None
    while True:
        response = client.get(f"{url}/results", {"cursor": cursor} if cursor else {})
        assert response.status_code == 200
        result = response.json()
        rows.extend(result["rows"])
        cursor = result["next"]
        if not cursor:
            break
    assert len(rows) == entry["row_count"]
    for expected in entry["labels"]:
        if "locator" in expected:
            (row,) = [row for row in rows if row["locator"] == expected["locator"]]
        else:
            # A vendor PDF has printed pages, but Cortex supplies the grid and row identifiers.
            (row,) = [row for row in rows if row["page"] == expected["page"]
                      and row["values"]["date"] == expected["date"]
                      and row["values"]["amount"] == expected["amount"]]
        values = row["values"]
        assert {field: values[field] for field in STATEMENT_FIELDS} == {
            field: expected[field] for field in STATEMENT_FIELDS
        }
        cell = row["cells"][values["column"]]
        assert cell["value"] == expected["quote"]
        block = reading.blocks.get(pk=row["block"])
        assert block.text[cell["start"]:cell["end"]] == expected["quote"]
        response = client.post(f"{url}/results/{row['id']}/review", {"action": "accept", "values": values},
                               format="json")
        assert response.status_code == 200
        anchor = TransactionDecision.objects.get(anchor_id=response.json()["anchor"]).anchor
        assert anchor.quote == expected["quote"]
        assert anchor.run_id == reading.pk and anchor.version_id == version.pk
        (segment,) = anchor.segments
        assert segment["block_id"] == block.pk
        assert (segment["start"], segment["end"]) == (cell["start"], cell["end"])
    check_statement_export(client, version, entry)
    return version


def check_statement_export(client, version, entry):
    listing = client.get(TRANSACTIONS, {"version": version.pk})
    assert listing.status_code == 200
    response = client.post(f"{TRANSACTIONS}/csv", {"preview": listing.json()["preview"]}, format="json")
    assert response.status_code == 200
    assert response["Cache-Control"] == "private, no-store"
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
    columns = ("date", "direction", "currency", "description", "quote", "position")
    for row in rows:
        assert row["source"] == version.evidence_item.label and row["source_hash"] == entry["sha256"]
    actual = Counter((Decimal(row["amount"]), row["quote_hash"], *(row[field] for field in columns)) for row in rows)
    expected = Counter((Decimal(label["amount"]), sha256(label["quote"].encode()).hexdigest(),
                        *(text_cell(label[field]) for field in columns)) for label in entry["labels"])
    assert actual == expected


def check_chat_attachments(client, base, source, expected):
    assert media_index.run(source.pk) == "done"
    response = client.get(f"{base}/media")
    assert response.status_code == 200
    files = {item["name"]: item for item in response.json()["files"]}
    for attachment in expected:
        item = files[attachment["name"]]
        assert any(link["seq"] == attachment["seq"] and link["status"] == "confirmed" for link in item["links"])
        response = client.get(f"{base}/media/{item['id']}/file", {"download": 1})
        assert response.status_code == 200
        assert sha256(b"".join(response.streaming_content)).hexdigest() == attachment["sha256"]


def check_chat(client, path, raw, entry):
    keys = ("profile_key", "timezone", "date_order", "self_name", "member_name")
    fields = {key: entry[key] for key in keys if key in entry}
    assert fields.get("profile_key") in {
        "whatsapp-android", "whatsapp-ios", "whatsapp-ios-nocomma", "sms-exporter", "kakao-en", "kakao-ko",
    }
    response = client.post("/api/chats/import", {
        "files": [SimpleUploadedFile(path.name, raw)], "proceeding": "C1", **fields,
    }, format="multipart")
    assert response.status_code == 200
    (imported,) = response.json()["results"]
    assert imported["status"] == "imported"
    source = chat.source_for(imported["label"])
    reading = chat.process(source)
    assert reading.status == "ready", reading.status
    transcript = load(source)
    base = chat.chat_base(imported["label"])
    assert reading.chat_messages.count() == entry["message_count"]
    for expected in entry["labels"]:
        seq = expected["seq"]
        message = reading.chat_messages.select_related("block").get(seq=seq)
        assert (message.sender, message.body_text, message.sent_at.isoformat()) == (
            expected["sender"], expected["body"], expected["sent_at"],
        )
        assert [message.line_start, message.line_end] == expected["lines"]
        assert [message.byte_start, message.byte_end] == expected["bytes"]
        raw_span = transcript.data[message.byte_start:message.byte_end]
        assert sha256(raw_span).hexdigest() == message.raw_sha256 == expected["raw_sha256"]
        response = client.post(f"{base}/anchor", {"from_seq": seq, "to_seq": seq}, format="json")
        assert response.status_code == 201
        anchor = response.json()
        assert anchor["alignment"]["status"] == "resolved"
        assert anchor["locator"]["lines"] == expected["lines"]
        assert anchor["quote"] == message.block.text.strip()
    if entry.get("attachments"):
        check_chat_attachments(client, base, source, entry["attachments"])
    return source.version


def qualify(client, user, directory, entries):
    assert entries, "Manifest must label at least one demo export"
    for entry in entries:
        assert all(entry[field] for field in ("vendor", "version", "locale", "export_method", "labels"))
        path = (directory / entry["path"]).resolve()
        assert path.is_relative_to(directory.resolve()), "Export path must be relative to the manifest directory"
        raw = path.read_bytes()
        assert sha256(raw).hexdigest() == entry["sha256"], path.name
        if entry["kind"] == "statement":
            version = check_statement(client, user, path, raw, entry)
        else:
            assert entry["kind"] == "chat"
            version = check_chat(client, path, raw, entry)
        url = f"/api/proceedings/C1/evidence/{version.evidence_item.label}/versions/{version.number}/file"
        response = client.get(url, {"download": 1})
        assert response.status_code == 200
        assert sha256(b"".join(response.streaming_content)).hexdigest() == entry["sha256"]
        assert sha256_of(path) == sha256_of(version.blob.path) == version.blob.sha256 == entry["sha256"]


def isolate_vault(settings, tmp_path):
    settings.VAULT_DIR = tmp_path / "vault"
    upload = settings.VAULT_DIR / "tmp"
    upload.mkdir(parents=True, exist_ok=True)
    settings.FILE_UPLOAD_TEMP_DIR = str(upload)


@pytest.mark.skipif(not os.environ.get(MANIFEST_ENV), reason="No vendor demo manifest")
def test_vendor_demo_exports(client, user, settings, tmp_path):
    isolate_vault(settings, tmp_path)
    manifest = Path(os.environ[MANIFEST_ENV]).resolve()
    qualify(client, user, manifest.parent, json.loads(manifest.read_text(encoding="utf-8"))["exports"])


def test_vendor_export_harness_with_synthetic_data(client, user, settings, tmp_path):
    isolate_vault(settings, tmp_path)
    statement = b"Date,Description,Debit,Credit,Currency\n2026-04-01,Refund,,15.50,CAD\n"
    message = "2026-04-01, 12:06 a.m. - Alex Doe: 환급 확인".encode()
    photo = media_samples.jpeg()
    media = f"2026-04-01, 12:07 a.m. - Alex Doe: {media_samples.PHOTO} (file attached)\n"
    transcript = media_samples.make_zip({media_samples.PHOTO: photo}, chat=message.decode() + "\n" + media)
    (tmp_path / "demo.csv").write_bytes(statement)
    (tmp_path / "demo.zip").write_bytes(transcript)
    meta = {"vendor": "synthetic", "version": "1", "locale": "en-CA", "export_method": "hand-written"}
    qualify(client, user, tmp_path, [
        {**meta, "path": "demo.csv", "kind": "statement", "sha256": sha256(statement).hexdigest(), "row_count": 1,
         "labels": [{"locator": "s1:r2", "date": "2026-04-01", "description": "Refund", "direction": "credit",
                     "currency": "CAD", "amount": "15.50", "quote": "15.50", "position": "CSV!D2 (line 2)"}]},
        {**meta, "path": "demo.zip", "kind": "chat", "sha256": sha256(transcript).hexdigest(),
         "profile_key": "whatsapp-android", "timezone": "UTC", "message_count": 2,
         "attachments": [{"seq": 2, "name": media_samples.PHOTO, "sha256": sha256(photo).hexdigest()}],
         "labels": [{"seq": 1, "sender": "Alex Doe", "body": "환급 확인", "sent_at": "2026-04-01T00:06:00+00:00",
                     "lines": [1, 1], "bytes": [0, len(message)], "raw_sha256": sha256(message).hexdigest()}]},
    ])
