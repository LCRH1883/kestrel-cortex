"""Verify immutable reviews travel through the normal push and pull paths."""

from copy import deepcopy
from uuid import uuid4

import pytest
from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import verify_anchor
from caseorg_core.citations.testing import grant
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.jobs import queue_extraction
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.sync import applier, push, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncDevice

from .document_models import TransactionDecision
from .services.document_jobs import execute
from .test_document_jobs import CSV, start


def _accept(client, version):
    url, items = start(client, version)
    execute(items.get().pk)
    row, = client.get(url + "/results").json()["rows"]
    route = f"{url}/results/{row['id']}/review"
    response = client.post(route, {"action": "accept", "values": row["values"]}, format="json")
    assert response.status_code == 200, response.content
    return row["block"]


@pytest.fixture
def review(user, client):
    version = ingest(user, CSV, "review.csv")
    process(version)
    since = serializer.latest_cursor()
    with transaction.atomic():
        _accept(client, version)
        changes = serializer.export_local_changes(user, since=since)["changes"]
        assert not any(c["model"] in {
            "analysis.DocumentJob", "analysis.DocumentJobItem", "analysis.DocumentRow",
        } for c in changes)
        decision, = [c for c in changes if c["model"] == "analysis.TransactionDecision"]
        anchor, = [c for c in changes if c["model"] == "citations.Anchor"]
        # Restore the receiving copy to its state before this review.
        transaction.set_rollback(True)
    return version, anchor, decision


def test_block_identity_survives_different_local_primary_keys(user, client):
    version = ingest(user, CSV, "remap.csv")
    since = serializer.latest_cursor()
    with transaction.atomic():
        process(version)
        original_block = _accept(client, version)
        changes = serializer.export_local_changes(user, since=since)["changes"]
        batch = [c for c in changes if c["model"] in {
            "extraction.ExtractionRun", "extraction.SourceBlock", "citations.Anchor", "analysis.TransactionDecision",
        }]
        anchor, = [c for c in batch if c["model"] == "citations.Anchor"]
        assert anchor["fields"]["segments"][0]["block_id"] is None
        transaction.set_rollback(True)
    # The receiving database will now allocate different primary keys for these blocks.
    for _ in range(2):
        summary = applier.apply_batch(batch, default_user=user)
        assert summary["applied"] == len(batch), summary
        kept = TransactionDecision.objects.get().anchor
        assert kept.segments[0]["block_id"] != original_block
        assert verify_anchor(kept)["status"] == "resolved"
        assert kept.quote == "10.25"


def test_unresolved_or_changed_statement_anchor_is_never_accepted(user, review):
    _, anchor, decision = review
    for mutation in ("block", "quote", "offset"):
        changed = deepcopy(anchor)
        if mutation == "block":
            changed["statement_anchor"]["block"] = str(uuid4())
        elif mutation == "quote":
            changed["fields"]["quote"] = "unverified"
        else:
            changed["fields"]["segments"][0]["end"] += 1
        summary = applier.apply_batch([changed, decision], default_user=user)
        assert summary["integrity_alarms"][0]["fields"] == ["segments"], summary
    assert not TransactionDecision.objects.exists()
    assert not Anchor.objects.filter(version=review[0]).exists()


def test_review_anchor_follows_its_case_even_when_source_is_shared(user, client):
    version = ingest(user, CSV, "shared.csv")
    process(version)
    other = Proceeding.objects.get(code="C2")
    grant(user, other, version.evidence_item, version.blob)
    cursor = serializer.latest_cursor()
    _accept(client, version)
    batch = serializer.export_local_changes(user, since=cursor, proceeding_uuids={str(uuid_for(other))})
    assert not any(c["model"] in {"citations.Anchor", "analysis.TransactionDecision"} for c in batch["changes"])


@pytest.mark.parametrize("legacy", [False, True])
def test_synced_history_never_credits_the_fallback_account(user, client, review, legacy):
    _, anchor, decision = review
    original = user.get_username()
    provenance = decision["fields"]["provenance"]
    assert provenance["reviewer"] == original
    if legacy:
        del provenance["reviewer"]
    user.username = "fallback-account"
    user.save(update_fields=["username"])
    summary = applier.apply_batch([decision, anchor], default_user=user)
    assert summary["applied"] == 2, summary
    assert TransactionDecision.objects.get().actor_id == user.pk
    row, = client.get("/api/proceedings/C1/intelligence/transactions").json()["rows"]
    assert row["reviewer"] == (None if legacy else original)


def test_invalid_reviewer_labels_raise_an_integrity_alarm(user, review):
    _, anchor, decision = review
    assert applier.apply_batch([anchor], default_user=user)["applied"] == 1
    for label in ("", "untrusted\nname", "a" * 151, ["invalid"]):
        changed = deepcopy(decision)
        changed["fields"]["provenance"]["reviewer"] = label
        summary = applier.apply_batch([changed], default_user=user)
        assert summary["integrity_alarms"][0]["fields"] == ["provenance"], summary
        assert not TransactionDecision.objects.exists()


def test_pull_replay_and_independent_review_alarm(user, review):
    _, anchor, decision = review
    for _ in range(2):
        summary = applier.apply_batch([decision, anchor], default_user=user)
        assert summary["applied"] == 2, summary
    duplicate = deepcopy(decision)
    duplicate["uuid"] = str(uuid4())
    duplicate["fields"]["description"] = "Different review"
    device, _ = SyncDevice.mint("Synthetic", uuid4(), user)
    for summary in (
        applier.apply_batch([duplicate], default_user=user),
        push.receive(device, [duplicate], serializer.latest_cursor()),
    ):
        assert summary["skipped"] == 1 and not summary["errors"], summary
        assert summary["integrity_alarms"][0]["fields"] == ["uuid"]
    kept = TransactionDecision.objects.get()
    assert str(uuid_for(kept)) == decision["uuid"]
    assert kept.description == decision["fields"]["description"]


def test_source_provenance_and_grant_checks(user, review):
    version, anchor, decision = review
    assert applier.apply_batch([anchor], default_user=user)["applied"] == 1
    for key, value in (("source_hash", "invalid"), ("reading", str(uuid4())), ("column", None)):
        damaged = deepcopy(decision)
        damaged["fields"]["provenance"][key] = value
        summary = applier.apply_batch([damaged], default_user=user)
        assert summary["integrity_alarms"][0]["fields"] == ["provenance"], summary
    assert not TransactionDecision.objects.exists()
    cursor = serializer.latest_cursor()
    device, _ = SyncDevice.mint("Synthetic", uuid4(), user)
    result = push.receive(device, [decision], cursor)
    assert result["applied"] == 1, result
    assert decision["uuid"] in {c["uuid"] for c in serializer.export_local_changes(user, since=cursor)["changes"]}
    UseGrant.objects.filter(acquisition__blob=version.blob).update(status=UseGrant.Status.REVOKED)
    assert decision["uuid"] not in {c["uuid"] for c in serializer.export_local_changes(user, since=cursor)["changes"]}


@pytest.mark.parametrize("old_rule", [False, True])
def test_imported_review_must_match_the_cited_row_and_column(user, review, old_rule):
    _, anchor, decision = review
    if old_rule:
        decision["fields"]["provenance"]["rule"] = "statement-v2"
    assert applier.apply_batch([anchor], default_user=user)["applied"] == 1
    for key, value, field in (
        ("locator", "s1:r3", "locator"),
        ("fingerprint", "a" * 64, "fingerprint"),
        ("source_key", "b" * 64, "provenance"),
        ("source_key", "", "provenance"),
        ("column", 2, "provenance"),
        ("column", 255, "provenance"),
    ):
        damaged = deepcopy(decision)
        fields = damaged["fields"]
        target = fields if key in fields else fields["provenance"]
        target[key] = value
        result = applier.apply_batch([damaged], default_user=user)
        assert result["integrity_alarms"][0]["fields"] == [field], (key, result)
    assert not TransactionDecision.objects.exists()
    assert applier.apply_batch([decision], default_user=user)["applied"] == 1


def test_review_on_later_reading_keeps_original_decision(user, client, review):
    version, anchor, decision = review
    queue_extraction(version)
    process(version)
    url, items = start(client, version)
    execute(items.get().pk)
    row, = client.get(url + "/results").json()["rows"]
    route = f"{url}/results/{row['id']}/review"
    assert client.post(route, {"action": "reject"}, format="json").status_code == 200
    kept = TransactionDecision.objects.get()
    assert kept.fingerprint != decision["fields"]["fingerprint"]
    assert kept.provenance["source_key"] == decision["fields"]["provenance"]["source_key"]
    summary = applier.apply_batch([anchor, decision], default_user=user)
    assert summary["integrity_alarms"][0]["fields"] == ["uuid"], summary
    assert not TransactionDecision.objects.get().accepted


def test_invalid_payment_data_cannot_enter_totals(user, review):
    _, anchor, decision = review
    assert applier.apply_batch([anchor], default_user=user)["applied"] == 1
    for key, value in [
        ("amount", None), ("amount", "0"), ("amount", "-1"), ("amount", "1.23456"),
        ("amount", "10000000000000000.00"), ("date", None), ("direction", "invalid"), ("currency", "cad"),
        ("account", ["not a name"]), ("account", "a" * 121), ("posting_date", "2026-02-30"),
        ("balance", "NaN"), ("balance", {}), ("balance", "1.00001"), ("source_key", ["bad"]),
    ]:
        fields = deepcopy(decision["fields"])
        payload = fields if key in fields else fields["provenance"]
        payload[key] = value
        summary = applier.apply_batch([{**decision, "fields": fields}], default_user=user)
        assert summary["integrity_alarms"] and not summary["errors"], (key, summary)
    assert not TransactionDecision.objects.exists()
