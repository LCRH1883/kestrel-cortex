"""Spreadsheet anchors must resolve to local source IDs even on a newly paired copy."""

from copy import deepcopy

import pytest
from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.fixtures import statement_xlsx
from caseorg_core.extraction.test_opendocument_layout import ledger
from caseorg_core.extraction.tests import anchor, client, ingest, process, user  # noqa: F401
from caseorg_core.sync import applier, hooks, serializer
from caseorg_core.sync.identity import uuid_for

from . import sheet_sync
from .models import Anchor
from .services import spreadsheet_label, verify_anchor


def multi_row(client, version):
    blocks = version.extraction_runs.get().blocks.order_by("order")[:2]
    segments = [{"block": block.block_key, "start": block.geometry["cells"][2][0],
                 "end": block.geometry["cells"][2][1]} for block in blocks]
    response = anchor(client, version, segments=segments)
    assert response.status_code == 201, response.content
    return response.json()


@pytest.mark.parametrize("kind", ["xlsx", "ods"])
def test_new_device_remaps_both_rows_and_replays_without_a_duplicate(user, client, kind):
    version = ingest(user, ledger() if kind == "ods" else statement_xlsx(), "fresh." + kind)
    since = serializer.latest_cursor()
    with transaction.atomic():
        process(version)
        quoted = multi_row(client, version)
        changes = serializer.export_local_changes(user, since=since)["changes"]
        changes = [c for c in changes if c["model"] in {
            "extraction.ExtractionRun", "extraction.SourceBlock", "citations.Anchor"}]
        change, = [c for c in changes if c.get("sheet_anchor") or c.get("reading_anchor")]
        assert all(s["block_id"] is None for s in change["fields"]["segments"])
        assert not hooks.supports_batch(changes, set())
        supported = {sheet_sync.CAPABILITY}
        if kind == "ods":
            assert not hooks.supports_batch(changes, supported)
            supported = {sheet_sync.READING_CAPABILITY}
        assert hooks.supports_batch(changes, supported)
        transaction.set_rollback(True)
    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert result["applied"] == len(changes), result
        saved = Anchor.objects.get(version=version)
        assert set(s["block_id"] for s in quoted["segments"]).isdisjoint(s["block_id"] for s in saved.segments)
        assert verify_anchor(saved)["status"] == "resolved"
        assert spreadsheet_label(saved) == "거래!C1, 거래!C2"
        assert saved.quote == "Debit\n10.25"


@pytest.fixture
def passage(user, client):
    v = ingest(user, b'Date,Description,Value\n2026-01-01,"Two\nlines",42.50\n', "two.csv")
    process(v)
    since = serializer.latest_cursor()
    with transaction.atomic():
        quote = multi_row(client, v)
        changes = serializer.export_local_changes(user, since=since)["changes"]
        row, = [c for c in changes if c.get("sheet_anchor")]
        c2 = Proceeding.objects.get(code="C2")
        other = serializer.export_local_changes(user, since=since, proceeding_uuids={uuid_for(c2)})
        assert not any(c.get("sheet_anchor") for c in other["changes"])
        transaction.set_rollback(True)
    return v, quote, row


def test_old_sender_integer_is_ignored_and_physical_csv_lines_survive(user, passage):
    v, quote, change = passage
    del change["sheet_anchor"]
    for segment in change["fields"]["segments"]:
        segment["block_id"] = 999999
    assert applier.apply_batch([change], default_user=user)["applied"] == 1
    saved = Anchor.objects.get(version=v)
    assert spreadsheet_label(saved) == quote["locator_label"] == "CSV!C1 (line 1), CSV!C2 (lines 2–3)"
    assert saved.quote == "Value\n42.50"


def test_ambiguous_or_unavailable_sheet_cannot_be_linked(user, passage):
    version, _, change = passage
    for bad in ("missing", "reverse", "duplicate", "offset", "quote"):
        damaged = deepcopy(change)
        segments = damaged["fields"]["segments"]
        if bad == "missing":
            segments[0]["block_key"] = "s1:r200"
        elif bad == "reverse":
            segments.reverse()
        elif bad == "duplicate":
            segments[0]["block_key"] = segments[1]["block_key"]
        elif bad == "offset":
            segments[1]["end"] = False
        else:
            damaged["fields"]["quote"] = "other"
        summary = applier.apply_batch([damaged], default_user=user)
        assert summary["integrity_alarms"][0]["fields"] == ["segments"], summary
    UseGrant.objects.filter(acquisition__blob=version.blob).update(status=UseGrant.Status.REVOKED)
    assert applier.apply_batch([change], default_user=user)["skipped"] == 1
    assert not Anchor.objects.filter(version=version).exists()
