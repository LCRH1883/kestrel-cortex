"""OpenDocument and Rich Text citations reopen their own reading, including after reprocessing."""

from copy import deepcopy

import pytest
from django.db import transaction

from caseorg_core.extraction import jobs
from caseorg_core.extraction.test_vendor_formats import _sample_odt
from caseorg_core.extraction.tests import anchor, base, client, ingest, process, user  # noqa: F401 (fixtures)
from caseorg_core.sync import applier, hooks, serializer

from . import sheet_sync
from .models import Anchor
from .services import verify_anchor


@pytest.mark.parametrize("ext, data, text, place", [
    ("odt", _sample_odt(), "검토 결과", "reading paragraph 2 (§ 1. Overview › 1.1 Korean Summary (계약 검토))"),
    ("rtf", rb"{\rtf1\ansi First\par \u54620?\u-20992? Second\par}", "한글", "reading paragraph 2"),
], ids=["odt", "rtf"])
def test_reading_opens_pinned_text(user, client, ext, data, text, place):
    version = ingest(user, data, "note." + ext)
    first = process(version)
    link = f"{base(version)}/reader"
    body = client.get(link).json()
    assert body["reader_kind"] == ext and body["citable"]
    response = anchor(client, version, block="p2", start=0, end=len(text))
    assert response.status_code == 201, response.content
    citation = response.json()
    assert citation["quote"] == text
    assert citation["locator_label"] == place
    jobs.queue_extraction(version)
    later = process(version)
    assert client.get(link).json()["run"]["id"] == later.id != first.id
    query = {"anchor": citation["id"]}
    pinned = client.get(link, query).json()
    assert pinned["historical"] and not pinned["citable"] and pinned["run"]["id"] == first.id
    assert client.get(link.replace("C1", "C2"), query).status_code == 404


@pytest.mark.parametrize("ext", ["odt", "rtf"])
def test_text_citation_sync_uses_local_paragraph_ids_and_checks_the_exact_quote(user, client, ext):
    data = _sample_odt() if ext == "odt" else rb"{\rtf1\ansi Start\par Second\par}"
    version = ingest(user, data, "note." + ext)
    since = serializer.latest_cursor()
    with transaction.atomic():
        first = process(version)
        blocks = first.blocks.order_by("order")[:2]
        segments = [{"block": b.block_key, "start": 0, "end": len(b.text)} for b in blocks]
        quoted = anchor(client, version, segments=segments).json()
        changes = [c for c in serializer.export_local_changes(user, since=since)["changes"] if c["model"] in {
            "extraction.ExtractionRun", "extraction.SourceBlock", "citations.Anchor"}]
        change, = [c for c in changes if c["model"] == "citations.Anchor"]
        assert all(s["block_id"] is None for s in change["fields"]["segments"])
        assert change["reading_anchor"] == ext
        assert not hooks.supports_batch(changes, {sheet_sync.CAPABILITY})
        assert hooks.supports_batch(changes, {sheet_sync.READING_CAPABILITY})
        transaction.set_rollback(True)
    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert result["applied"] == len(changes), result
        saved = Anchor.objects.get(version=version)
        assert set(s["block_id"] for s in quoted["segments"]).isdisjoint(s["block_id"] for s in saved.segments)
        assert verify_anchor(saved)["status"] == "resolved" and saved.quote == quoted["quote"]
    for field, wrong in [("reading_anchor", "pdf"), ("sheet_anchor", True), ("mention_anchor", {})]:
        damaged = deepcopy(change)
        damaged[field] = wrong
        assert applier.apply_batch([damaged], default_user=user)["integrity_alarms"]
    damaged = deepcopy(change)
    damaged["fields"]["segments"][0]["end"] -= 1
    assert applier.apply_batch([damaged], default_user=user)["integrity_alarms"]
