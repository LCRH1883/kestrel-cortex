"""Plain quotations outside the spreadsheet, chat and suggestion workflows on another installation."""

from copy import deepcopy

import pytest
from django.db import transaction

from caseorg_core.documents.fixtures import text_pdf
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction import fixtures
from caseorg_core.extraction.tests import ingest, process, user  # noqa: F401
from caseorg_core.sync import applier, serializer

from .models import Anchor
from .services import Segment, create_text_anchor, verify_anchor


def _passage(user, version, run, sections):
    blocks = run.blocks.filter(page__isnull=sections).exclude(text="").order_by("order")[:2]
    chosen = list(blocks)
    assert chosen
    segments = [Segment(block=b.block_key if sections else None, page=b.page, end=len(b.text)) for b in chosen]
    return create_text_anchor(version=version, user=user, segments=segments)


@pytest.mark.parametrize("ext,sections", [("html", True), ("md", True), ("docx", True), ("docx", False), ("pdf", False)])
def test_plain_quote_transfers_to_new_block_ids_and_replays_exactly(user, ext, sections):
    data = {"html": lambda: "<p>Entry</p><p>3월 2일</p>".encode(),
            "md": lambda: "Entry\n\n3월 2일\n".encode(), "docx": fixtures.notice_docx,
            "pdf": lambda: text_pdf([["Page one"], ["Page two"]])}
    version = ingest(user, data[ext](), "passages." + ext)
    since = serializer.latest_cursor()
    with transaction.atomic():
        run = process(version)
        source = _passage(user, version, run, sections)
        original = [seg["block_id"] for seg in source.segments]
        changes = [c for c in serializer.export_local_changes(user, since=since)["changes"] if c["model"] in {
            "documents.Blob", "extraction.Rendition", "extraction.ExtractionRun", "extraction.SourceBlock",
            "citations.Anchor"}]
        wire, = [row for row in changes if row["model"] == "citations.Anchor"]
        assert all(seg["block_id"] is None for seg in wire["fields"]["segments"])
        transaction.set_rollback(True)

    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert result["applied"] == len(changes), result
        received = Anchor.objects.get(version=version)
        assert received.quote == source.quote
        assert {s["block_id"] for s in received.segments}.isdisjoint(original)
        assert verify_anchor(received)["status"] == "resolved"

    wrong = deepcopy(wire)
    wrong["fields"]["segments"][0]["end"] -= 1
    assert applier.apply_batch([wrong], default_user=user)["integrity_alarms"]
    UseGrant.objects.filter(acquisition__blob=version.blob).update(status=UseGrant.Status.REVOKED)
    assert not applier.apply_batch([wire], default_user=user)["applied"]


def test_untagged_legacy_passage_uses_its_pinned_reading_only(user):
    version = ingest(user, b"Older text\n\nDifferent body", "early.md")
    run = process(version)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        quote = _passage(user, version, run, True)
        saved = next(c for c in serializer.export_local_changes(user, since=cursor)["changes"]
                     if c["model"] == "citations.Anchor")
        transaction.set_rollback(True)
    saved.pop("evidence_link_anchor", None)
    for seg in saved["fields"]["segments"]:
        seg["block_id"] = 999999
    assert applier.apply_batch([saved], default_user=user)["applied"] == 1
    received = Anchor.objects.get(version=version)
    assert received.quote == quote.quote and received.segments == quote.segments
    assert verify_anchor(received)["status"] == "resolved"


def test_block_on_later_sync_page_releases_quote_only_after_validating_the_text(user):
    version = ingest(user, b"First line\n\nA later paragraph", "arrivals.md")
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        run = process(version)
        quote = _passage(user, version, run, True)
        changes = serializer.export_local_changes(user, since=cursor)["changes"]
        parents = [c for c in changes if c["model"] == "extraction.ExtractionRun"]
        blocks = [c for c in changes if c["model"] == "extraction.SourceBlock"]
        wire, = [c for c in changes if c["model"] == "citations.Anchor"]
        transaction.set_rollback(True)

    assert len(blocks) == 2
    waiting = applier.apply_batch([*parents, blocks[0], wire], default_user=user)
    assert waiting["held"] == 1 and not Anchor.objects.filter(version=version).exists()
    delivered = applier.apply_batch([blocks[1]], default_user=user)
    assert not delivered["errors"]
    saved = Anchor.objects.get(version=version)
    assert saved.quote == quote.quote and verify_anchor(saved)["status"] == "resolved"


def test_an_unchanged_replay_can_repair_only_local_ids_not_a_moved_or_edited_quote(user):
    version = ingest(user, b"First\n\nLast", "restore.md")
    run = process(version)
    cursor = serializer.latest_cursor()
    quote = _passage(user, version, run, True)
    changes = serializer.export_local_changes(user, since=cursor)["changes"]
    wire, = [c for c in changes if c["model"] == "citations.Anchor"]
    stale = [{**s, "block_id": 999999} for s in quote.segments]
    Anchor.objects.filter(pk=quote.pk).update(segments=stale)
    wrong = deepcopy(wire)
    wrong["fields"]["quote"] = "Another assertion"
    assert applier.apply_batch([wrong], default_user=user)["integrity_alarms"]
    assert Anchor.objects.get(pk=quote.pk).segments == stale
    backwards = deepcopy(wire)
    backwards["evidence_link_anchor"]["blocks"].reverse()
    assert applier.apply_batch([backwards], default_user=user)["integrity_alarms"]
    assert Anchor.objects.get(pk=quote.pk).segments == stale
    assert applier.apply_batch([wire], default_user=user)["applied"] == 1
    assert Anchor.objects.get(pk=quote.pk).segments == quote.segments
