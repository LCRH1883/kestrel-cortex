"""CSV previews, immutable reread generations and access checks, using synthetic uploads."""

from types import SimpleNamespace

import pytest
from django.core import signing
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents.models import UseGrant

from . import api, sheets
from .models import ExtractionRun
from .tests import anchor, base, client, ingest, process, user  # noqa: F401 (fixtures)

# Both separators are plausible. Automatic detection chooses comma. Explicitly
# splitting on pipe changes both the cell boundaries and the citable text.
SOURCE = b"Name,Notes|Amount\nItem 1,Deposit|12.3400\n"
OPTIONS = {"delimiter": "|", "encoding": "cp1252"}


@pytest.fixture
def version(user):
    version = ingest(user, SOURCE, "transactions.csv")
    assert process(version).status == ExtractionRun.Status.READY
    return version


def post(client, version, options=OPTIONS, **extra):
    return client.post(f"{base(version)}/csv", {"options": options, **extra}, format="json")


def sample(client, version):
    response = post(client, version)
    assert response.status_code == 200, response.content
    assert "no-store" in response["Cache-Control"]
    return response.json()


def test_reviewed_settings_are_logged_without_values_or_previews(client, version, monkeypatch):
    events = AuditEvent.objects.filter(action=actions.CSV_SETTINGS_APPLIED)
    token = sample(client, version)["preview"]
    assert not events.exists()
    with monkeypatch.context() as patch:
        patch.setattr(api.audit, "record", lambda *args, **kwargs: None)
        failed = post(client, version, preview=token)
        assert failed.status_code == 400 and "No reading was queued" in failed.json()["detail"]
    assert version.extraction_runs.count() == 1 and not events.exists()
    assert post(client, version, preview=token).status_code == 202
    assert post(client, version, preview=token).status_code == 409
    event = events.get()
    assert event.target_id == str(version.pk) and event.proceeding_code == "C1"
    assert event.detail == {"generation": 2, **OPTIONS, "quoting": "double"}


def test_csv_preview_binds_quoting_and_preserves_it_on_reread(client, version):
    options = {**OPTIONS, "quoting": "single"}
    sample = post(client, version, options).json()
    assert sample["quotechar"] == "'"
    assert sample["record_numbers"] == [1, 2]
    assert post(client, version, {**options, "quoting": "none"}, preview=sample["preview"]).status_code == 409
    assert post(client, version, options, preview=sample["preview"]).status_code == 202
    run = process(version)
    assert run.status == ExtractionRun.Status.READY
    assert run.details["csv_options"] == options
    assert run.details["quotechar"] == "'"


def test_reread_retains_pinned_citation_and_row(client, version):
    reader = f"{base(version)}/reader"
    before = client.get(reader).json()
    row = before["blocks"][1]
    assert row["text"] == "Item 1\tDeposit|12.3400"
    start, end = row["cells"][1]
    selection = {"run_id": before["run"]["id"], "block": row["key"], "start": start, "end": end}
    citation = anchor(client, version, **selection).json()
    assert citation["quote"] == "Deposit|12.3400"
    assert client.get(reader, {"anchor": citation["id"]}).json()["historical"] is False

    preview = sample(client, version)
    assert preview["rows"] == [["Name,Notes", "Amount"], ["Item 1,Deposit", "12.3400"]]
    assert preview["line_ranges"] == [[1, 1], [2, 2]]
    assert preview["csv_options"] == OPTIONS
    assert version.extraction_runs.count() == 1

    applied = post(client, version, preview=preview["preview"])
    assert applied.status_code == 202 and applied.json()["generation"] == 2
    assert post(client, version).status_code == 409
    assert post(client, version, preview=preview["preview"]).status_code == 409
    assert process(version).status == ExtractionRun.Status.READY

    latest = client.get(reader).json()
    assert latest["run"]["generation"] == 2
    assert latest["run"]["details"]["csv_options"] == OPTIONS
    assert latest["blocks"][1]["text"] == "Item 1,Deposit\t12.3400"
    assert latest["citable"] and not latest["historical"]
    # The same offsets are still in bounds, but they now describe different cells.
    assert anchor(client, version, **selection).status_code == 409
    stale_comment = client.post(f"{base(version)}/comments", {"anchor": selection, "body": "Check"}, format="json")
    assert stale_comment.status_code == 409
    assert post(client, version, preview=preview["preview"]).status_code == 409
    assert version.extraction_runs.count() == 2

    for pin in ({"anchor": citation["id"]}, {"row": row["id"]}):
        earlier = client.get(reader, pin).json()
        assert earlier["historical"] and not earlier["citable"]
        assert earlier["latest_run"]["generation"] == 2
        assert earlier["run"]["id"] == before["run"]["id"]
        assert earlier["blocks"] == before["blocks"]
    saved = client.get(f"/api/proceedings/C1/anchors/{citation['id']}").json()
    assert saved["quote"] == citation["quote"] and saved["alignment"]["status"] == "resolved"
    assert version.blob.path.read_bytes() == SOURCE


def test_reject_bad_options_altered_expired_or_cross_source_tokens(client, user, version, monkeypatch):
    assert post(client, version, {"encoding": "invalid"}).status_code == 400
    assert post(client, version, {"delimiter": "::"}).status_code == 400
    assert post(client, version, []).status_code == 400
    with monkeypatch.context() as clock:
        clock.setattr(signing.TimestampSigner, "timestamp", lambda self: signing.b62_encode(1))
        expired = sample(client, version)["preview"]
    token = sample(client, version)["preview"]
    for invalid in (expired, token + "bad", "", ["bad"], "x" * 1025):
        assert post(client, version, preview=invalid).status_code == 409
    assert post(client, version, {"delimiter": ","}, preview=token).status_code == 409

    other = ingest(user, b"Name,Amount\nItem,12.3400\n", "another.csv")
    assert process(other).status == ExtractionRun.Status.READY
    assert post(client, other, preview=token).status_code == 409
    row = version.extraction_runs.get().blocks.order_by("order").first()
    citation = anchor(client, version, block=row.block_key, start=0, end=4).json()
    for pin in ({"row": row.pk}, {"anchor": citation["id"]}):
        assert client.get(f"{base(other)}/reader", pin).status_code == 404
    assert version.extraction_runs.count() == other.extraction_runs.count() == 1


@pytest.mark.parametrize("options", [OPTIONS, {**OPTIONS, "quoting": "none"}])
def test_retry_preserves_custom_csv_options(client, version, monkeypatch, options):
    token = post(client, version, options).json()["preview"]
    assert post(client, version, options, preview=token).status_code == 202
    with monkeypatch.context() as worker:
        worker.setattr(sheets, "MAX_ROWS", 1)
        assert process(version).status == ExtractionRun.Status.NEEDS_REVIEW
    reader = client.get(f"{base(version)}/reader").json()
    assert reader["latest_run"]["generation"] == 2 and reader["run"]["generation"] == 1
    assert reader["blocks"][1]["text"] == "Item 1\tDeposit|12.3400"
    response = client.post(f"{base(version)}/retry")
    assert response.status_code == 202
    retried = process(version)
    assert retried.generation == 3 and retried.status == ExtractionRun.Status.READY
    assert retried.details["csv_options"] == options
    assert retried.blocks.get(block_key="s1:r2").text == "Item 1,Deposit\t12.3400"


def test_csv_can_be_previewed_after_initial_read_failure(client, user, monkeypatch):
    version = ingest(user, SOURCE, "initial_failure.csv")
    assert post(client, version).status_code == 409
    with monkeypatch.context() as worker:
        worker.setattr(sheets, "MAX_ROWS", 1)
        assert process(version).status == ExtractionRun.Status.NEEDS_REVIEW
    assert not client.get(f"{base(version)}/reader").json()["blocks"]
    token = sample(client, version)["preview"]
    assert post(client, version, preview=token).status_code == 202
    assert process(version).status == ExtractionRun.Status.READY


def test_csv_access_checked_before_preview_apply_and_pinned_read(client, version, monkeypatch):
    token = sample(client, version)["preview"]
    row = version.extraction_runs.get().blocks.order_by("order").first()
    assert post(APIClient(), version).status_code == 403
    wrong_case = base(version).replace("/C1/", "/C2/")
    assert client.post(f"{wrong_case}/csv", {"options": OPTIONS}, format="json").status_code == 404

    def unreadable(_):
        pytest.fail("A denied request must not read the vault")

    monkeypatch.setattr(api, "sha256_of", unreadable)
    with monkeypatch.context() as denied:
        denied.setattr(api.policy, "decide", lambda *args, **kwargs: SimpleNamespace(allowed=False))
        assert post(client, version).status_code == 404
        assert post(client, version, preview=token).status_code == 404
        assert client.get(f"{base(version)}/reader", {"row": row.pk}).status_code == 404

    UseGrant.objects.filter(acquisition__evidence_item=version.evidence_item).update(status="revoked")
    assert post(client, version).status_code == 404
    assert post(client, version, preview=token).status_code == 404
    assert client.get(f"{base(version)}/reader", {"row": row.pk}).status_code == 404
    assert version.extraction_runs.count() == 1


def test_csv_integrity_checked_for_preview_and_apply(client, version, monkeypatch):
    token = sample(client, version)["preview"]
    monkeypatch.setattr(api, "sha256_of", lambda path: "0" * 64)
    assert post(client, version).status_code == 409
    assert post(client, version, preview=token).status_code == 409
    assert version.extraction_runs.count() == 1
