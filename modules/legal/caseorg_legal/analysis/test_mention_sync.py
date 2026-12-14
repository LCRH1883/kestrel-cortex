"""Mention reviews travel between copies only when the receiving copy can check them. Invented names and documents."""

from copy import deepcopy
from uuid import uuid4

import pytest
from django.db import transaction

from caseorg_core.ai.services.mention_candidates import ENGINE
from caseorg_core.cases.models import Party
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import Segment, create_text_anchor, verify_anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.jobs import queue_extraction
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.sync import applier, hooks, push, serializer
from caseorg_core.sync.identity import uuid_for, uuid_for_pk
from caseorg_core.sync.models import SyncDevice

from .mention_models import MentionDecision, MentionRow
from .services import document_jobs as jobs
from .services.decision_anchors import mention_block
from .test_mention_jobs import NOTES, finish, people, scan  # noqa: F401

FEATURE = "mention-reviews-v1"
SYNCED = {"extraction.ExtractionRun", "extraction.SourceBlock", "citations.Anchor", "analysis.MentionDecision"}
LOCAL = {"analysis.MentionRow", "analysis.DocumentJob", "analysis.DocumentJobItem", "analysis.DocumentRow"}


def _pdf():
    from fpdf import FPDF

    doc = FPDF()
    doc.set_font("Helvetica", size=12)
    for line in ("Alex Kim met Jordan Kim on 2025-03-04.", "Kim wrote back."):
        doc.add_page()
        doc.cell(0, 10, text=line)
    return bytes(doc.output())


def _scanned(client, version):
    _, items = scan(client, version)
    finish(items)
    return items.get()


def _row(item, written, kind="name"):
    return MentionRow.objects.filter(item=item, kind=kind, written=written).select_related("block").order_by("pk")[0]


def decide(user, item, row, outcome, party=None, reading=""):
    """The canonical write path from the increment contract, without the review API."""
    block = row.block
    segment = (Segment(page=block.page, start=row.start, end=row.end) if block.page is not None
               else Segment(block=block.block_key, start=row.start, end=row.end))
    anchor = create_text_anchor(version=item.version, segments=[segment], user=user, run=item.run)
    assert anchor.quote == row.written == block.text[row.start:row.end]
    people = [str(u) for u in (uuid_for_pk(Party, pk) for pk in row.candidates) if u]
    decision = MentionDecision.objects.create(
        proceeding=item.job.proceeding, anchor=anchor, actor=user, fingerprint=row.fingerprint, locator=row.locator,
        kind=row.kind, outcome=outcome, party=party, reading=reading,
        provenance={
            "reading": str(uuid_for(item.run)), "source_hash": item.source_hash, "source_key": row.source_key,
            "rule": item.rule, "engine": ENGINE, "written": row.written, "term": row.term, "start": row.start,
            "end": row.end, "candidates": people, "offered": people, "readings": list(row.readings),
            "precision": row.precision, "segment": row.segment, "reviewer": user.get_username()[:150],
            "rejections": [],
        })
    assert jobs.log(item.job, outcome, "mentions", decision=decision.pk, version=item.version_id,
                    reading=item.run_id, generation=item.run.generation, rule=item.rule, rejections=0)
    return decision


def _export(user, since):
    changes = serializer.export_local_changes(user, since=since)["changes"]
    assert not any(c["model"] in LOCAL for c in changes)
    return [c for c in changes if c["model"] in SYNCED]


def _one(changes, model):
    found, = [c for c in changes if c["model"] == model]
    return found


@pytest.fixture
def review(user, client, people):
    """A linked name and a chosen date, exported and then undone so this copy can receive them."""
    alex = people[0]
    version = ingest(user, NOTES, "sync notes.md")
    process(version)
    item = _scanned(client, version)
    since = serializer.latest_cursor()
    with transaction.atomic():
        name = decide(user, item, _row(item, "Alex Kim"), "linked", party=alex)
        date = decide(user, item, _row(item, "03/04/2025", "date"), "date_reading", reading="2025-03-04")
        changes = _export(user, since)
        made = {"name": str(uuid_for(name)), "date": str(uuid_for(date))}
        transaction.set_rollback(True)
    by_uuid = {c["uuid"]: c for c in changes}
    out = {}
    for key, uid in made.items():
        out[key] = by_uuid[uid]
        out[key + "_anchor"] = by_uuid[out[key]["fields"]["anchor"]]
    return version, item, out


@pytest.mark.parametrize("kind", ["markdown", "pdf"])
def test_block_identity_survives_different_local_primary_keys(user, client, people, kind):
    data, name = (NOTES, "remap notes.md") if kind == "markdown" else (_pdf(), "remap letters.pdf")
    version = ingest(user, data, name)
    since = serializer.latest_cursor()
    with transaction.atomic():
        process(version)
        item = _scanned(client, version)
        row = _row(item, "Alex Kim")
        original = row.block_id
        decide(user, item, row, "linked", party=people[0])
        batch = _export(user, since)
        anchor = _one(batch, "citations.Anchor")
        assert anchor["fields"]["segments"][0]["block_id"] is None and "mention_anchor" in anchor
        assert (anchor["fields"]["segments"][0]["page"] is None) == (kind == "markdown")
        transaction.set_rollback(True)
    # The receiving database now allocates different primary keys for these blocks.
    for _ in range(2):
        summary = applier.apply_batch(batch, default_user=user)
        assert summary["applied"] == len(batch), summary
        kept = MentionDecision.objects.get()
        assert kept.anchor.segments[0]["block_id"] != original
        assert verify_anchor(kept.anchor)["status"] == "resolved" and mention_block(kept.anchor) is not None
        assert kept.anchor.quote == "Alex Kim" and kept.party_id == people[0].pk


def test_changed_anchor_is_never_accepted(user, review):
    version, _, changes = review
    for mutation in ("block", "quote", "offset", "page", "statement"):
        changed = deepcopy(changes["name_anchor"])
        segment = changed["fields"]["segments"][0]
        if mutation == "block":
            changed["mention_anchor"]["block"] = str(uuid4())
        elif mutation == "quote":
            changed["fields"]["quote"] = "unverified"
        elif mutation == "offset":
            segment["end"] += 1
        elif mutation == "page":
            segment["page"] = 1
        else:
            changed["statement_anchor"] = changed["mention_anchor"]
        summary = applier.apply_batch([changed, changes["name"]], default_user=user)
        assert summary["integrity_alarms"][0]["fields"] == ["segments"], (mutation, summary)
    assert not MentionDecision.objects.exists()
    assert not Anchor.objects.filter(version=version).exists()


def _damage(change, key, value):
    damaged = deepcopy(change)
    fields = damaged["fields"]
    # "p:" names a provenance key: "reading" is also a field.
    target, key = (fields["provenance"], key[2:]) if key.startswith("p:") else (fields, key)
    if value is KeyError:
        del target[key]
    elif callable(value):
        target[key] = value(target[key])
    else:
        target[key] = value
    return damaged


def test_tampered_review_raises_an_alarm_and_applies_nothing(user, review):
    _, _, changes = review
    for anchor in ("name_anchor", "date_anchor"):
        assert applier.apply_batch([changes[anchor]], default_user=user)["applied"] == 1
    cases = [
        ("name", "fingerprint", "a" * 64, "fingerprint"),
        ("name", "p:source_key", "b" * 64, "provenance"),
        ("name", "p:reading", str(uuid4()), "provenance"),
        ("name", "p:source_hash", "0" * 64, "provenance"),
        ("name", "p:written", "Alex", "provenance"),
        ("name", "p:start", lambda v: v + 1, "provenance"),
        ("name", "p:end", lambda v: str(v), "provenance"),
        ("name", "p:candidates", [1], "provenance"),
        ("name", "p:rejections", [1], "provenance"),
        ("name", "p:term", "kim", "term"),
        ("name", "p:offered", ["not a uuid"], "provenance"),
        ("name", "p:offered", [], "party"),
        ("name", "p:offered", lambda v: [str(uuid4())], "party"),
        ("name", "p:reviewer", "", "provenance"),
        ("name", "p:rule", KeyError, "provenance"),
        ("name", "locator", "key:L99", "locator"),
        ("name", "outcome", "none_of_them", "party"),
        ("name", "outcome", "date_reading", "outcome"),
        ("name", "party", None, "party"),
        ("name", "kind", "date", "outcome"),
        ("date", "reading", "2025-04-05", "reading"),
        ("date", "reading", "03/04/2025", "reading"),
        ("date", "reading", "", "reading"),
        ("date", "outcome", "not_date", "reading"),
        ("date", "p:readings", ["4 March"], "provenance"),
        ("date", "p:readings", ["2025-03-04"], "reading"),
        ("date", "p:engine", "another-engine-v9", "engine"),
        ("date", "p:offered", lambda v: [str(uuid4())], "provenance"),
    ]
    for which, key, value, field in cases:
        summary = applier.apply_batch([_damage(changes[which], key, value)], default_user=user)
        assert summary["integrity_alarms"][0]["fields"] == [field] and not summary["errors"], (key, summary)
    assert not MentionDecision.objects.exists()
    other = deepcopy(changes["name"])
    other["fields"]["anchor"] = changes["date_anchor"]["uuid"]  # a valid anchor on another occurrence
    assert applier.apply_batch([other], default_user=user)["integrity_alarms"]
    assert applier.apply_batch([changes["name"], changes["date"]], default_user=user)["applied"] == 2


def test_replay_is_idempotent_and_an_independent_review_raises_an_alarm(user, review):
    _, _, changes = review
    batch = [changes["name"], changes["name_anchor"]]
    for _ in range(2):
        summary = applier.apply_batch(batch, default_user=user)
        assert summary["applied"] == 2, summary
    duplicate = deepcopy(changes["name"])
    duplicate["uuid"] = str(uuid4())
    duplicate["fields"]["outcome"] = "not_person"
    duplicate["fields"]["party"] = None
    device, _ = SyncDevice.mint("Synthetic", uuid4(), user)
    for summary in (applier.apply_batch([duplicate], default_user=user),
                    push.receive(device, [duplicate], serializer.latest_cursor())):
        assert summary["skipped"] == 1 and not summary["errors"], summary
        assert summary["integrity_alarms"][0]["fields"] == ["uuid"]
    kept = MentionDecision.objects.get()
    assert str(uuid_for(kept)) == changes["name"]["uuid"] and kept.outcome == "linked"


def test_source_not_visible_in_the_case_waits(user, review):
    version, item, changes = review
    assert applier.apply_batch([changes["name_anchor"]], default_user=user)["applied"] == 1
    UseGrant.objects.filter(acquisition__blob=version.blob).update(status=UseGrant.Status.REVOKED)
    summary = applier.apply_batch([changes["name"]], default_user=user)
    assert summary["skipped"] == 1 and not summary["integrity_alarms"] and not summary["errors"], summary
    assert not MentionDecision.objects.exists()
    since = serializer.latest_cursor()
    decide(user, item, _row(item, "Jordan Kim"), "not_person")
    assert not _export(user, since), "a review is never sent from a case where its source is not visible"


def test_kept_wording_and_a_later_reading_both_travel(user, client, review):
    _, item, _ = review
    row = _row(item, "03/04/2025", "date")
    since = serializer.latest_cursor()
    with transaction.atomic():
        decide(user, item, row, "keep_readings")
        decide(user, item, row, "date_reading", reading="2025-04-03")
        batch = _export(user, since)
        transaction.set_rollback(True)
    assert sorted(c["model"] for c in batch).count("analysis.MentionDecision") == 2
    for _ in range(2):
        summary = applier.apply_batch(batch, default_user=user)
        assert summary["applied"] == 4 and not summary["integrity_alarms"], summary
    assert sorted(MentionDecision.objects.values_list("outcome", "reading")) == [
        ("date_reading", "2025-04-03"), ("keep_readings", "")]
    opened = deepcopy(_one([c for c in batch if c["fields"].get("outcome") == "keep_readings"],
                           "analysis.MentionDecision"))
    opened["uuid"] = str(uuid4())
    assert applier.apply_batch([opened], default_user=user)["integrity_alarms"][0]["fields"] == ["uuid"]


def test_review_on_a_later_reading_keeps_the_original_decision(user, client, people, review):
    version, _, changes = review
    queue_extraction(version)
    process(version)
    later = _scanned(client, version)
    row = _row(later, "Alex Kim")
    assert row.source_key == changes["name"]["fields"]["provenance"]["source_key"]
    decide(user, later, row, "none_of_them")
    summary = applier.apply_batch([changes["name_anchor"], changes["name"]], default_user=user)
    assert summary["integrity_alarms"][0]["fields"] == ["uuid"], summary
    assert MentionDecision.objects.get().outcome == "none_of_them"


def test_mention_reviews_need_a_receiver_that_understands_them(review):
    _, _, changes = review
    for change in changes.values():
        assert not hooks.supports_batch([change], set())
        assert hooks.supports_batch([change], {FEATURE})
    assert FEATURE in hooks.capabilities()
