"""A synthetic sender and fresh receiver sharing identities, never integer row IDs."""

from uuid import uuid4

from django.db import transaction

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import accept_proposal, create_proposal, serialize_proposal
from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event
from caseorg_core.citations.services import Segment, create_text_anchor, verify_anchor
from caseorg_core.documents.fixtures import text_pdf
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.review import policy
from caseorg_core.sync import applier, hooks, serializer
from caseorg_core.sync.models import SyncDevice
from caseorg_core.sync.s3_testing import HubTransport
from caseorg_core.tasks.models import Task

from .models import GraphSuggestion
from .services import suggestions, timeline_discovery, timeline_result_sync, timeline_sync

PLANNING = {
    "ai.Proposal", "tasks.Task", "chronology.Event", "chronology.EventLink", "chronology.EventAccount",
    "citations.Anchor", "extraction.ExtractionRun", "extraction.SourceBlock",
}
TIMELINE = PLANNING | {"analysis.GraphSuggestion", "analysis.SuggestionCitation", "analysis.SuggestionReview"}


def _batch(user, cursor, models):
    return [row for row in serializer.export_local_changes(user, since=cursor)["changes"] if row["model"] in models]


def _old_peer(user, cursor, capability):
    device, token = SyncDevice.mint("Older synthetic copy", uuid4(), user)
    old_capabilities = ",".join(name for name in hooks.capabilities() if name != capability)
    url = f"https://hub.example/api/sync/v1/changes?since={cursor}"
    transport = HubTransport()
    status, response = transport.request_json("GET", f"{url}&capabilities={old_capabilities}", token=token)
    assert status == 409 and response["code"] == "update_desktop" and "changes" not in response
    device.refresh_from_db()
    assert device.last_cursor == 0


def test_agent_task_and_event_replay_with_local_links_and_revoked_source(user):
    case = Proceeding.objects.get(code="C1")
    version = ingest(user, text_pdf([["The synthetic inspection happened on May 8, 2026."]]), "inspection.pdf")
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        run = process(version)
        block = run.blocks.get(page=1)
        anchor = create_text_anchor(version=version, run=run, user=user,
                                    segments=[Segment(page=1, start=0, end=len(block.text))])
        task = create_proposal(user, case, kind=Proposal.Kind.TASK, title="Review inspection",
                               payload={"description": "Review the synthetic inspection."}, destination=policy.UI)
        event = create_proposal(user, case, kind=Proposal.Kind.EVENT, title="Record inspection",
                                payload={"description": "Synthetic inspection", "date_start": "2026-05-08",
                                         "anchor_id": anchor.pk}, destination=policy.UI)
        task, _ = accept_proposal(task, user)
        event, _ = accept_proposal(event, user)
        old_task = serialize_proposal(user, task)["created_object_id"]
        old_event = serialize_proposal(user, event)["created_object_id"]
        changes = _batch(user, cursor, PLANNING)
        assert not hooks.supports_batch(changes, set(hooks.capabilities()) - {"planning-results-v1"})
        _old_peer(user, cursor, "planning-results-v1")
        transaction.set_rollback(True)

    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert result["applied"] == len(changes), result
    task = Proposal.objects.get(kind=Proposal.Kind.TASK, title="Review inspection")
    event = Proposal.objects.get(kind=Proposal.Kind.EVENT, title="Record inspection")
    task_payload = serialize_proposal(user, task)
    event_payload = serialize_proposal(user, event)
    assert task_payload["created_object_id"] == str(Task.objects.get(title="Review inspection").pk) != old_task
    assert event_payload["created_object_id"] == str(Event.objects.get(description="Synthetic inspection").pk) != old_event
    source = Event.objects.get(description="Synthetic inspection").accounts.get().anchor
    assert source.pk != anchor.pk and source.segments[0]["block_id"] != block.pk
    assert verify_anchor(source)["status"] == "resolved"

    UseGrant.objects.filter(acquisition__blob=version.blob, proceeding=case).update(status=UseGrant.Status.REVOKED)
    hidden = serialize_proposal(user, event)
    assert not hidden["created_object_id"] and not hidden["citations"]
    event_row, = [row for row in changes if row["model"] == "chronology.Event"]
    assert timeline_result_sync.MARKER in event_row
    refused = applier.apply_batch([event_row], default_user=user)
    assert not refused["applied"] and refused["skipped"] == 1
    assert serialize_proposal(user, task)["created_object_id"] == task_payload["created_object_id"]


def test_timeline_review_replays_with_local_source_result_and_capability(client, user):
    case = Proceeding.objects.get(code="C1")
    wording = "The synthetic warehouse opened on May 9, 2026."
    version = ingest(user, text_pdf([[wording]]), "warehouse.pdf")
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        run = process(version)
        timeline_discovery.discover(user, case, run)
        proposal = GraphSuggestion.objects.get(rule=timeline_discovery.RULE)
        original_anchor = proposal.citations.get().anchor_id
        url = f"/api/proceedings/C1/analysis/suggestions/{proposal.local_id}"
        response = client.post(f"{url}/review", {"revision": proposal.revision, "action": "accept"}, format="json")
        assert response.status_code == 200, response.content
        old_event = response.json()["accepted"]["id"]
        changes = _batch(user, cursor, TIMELINE)
        assert not hooks.supports_batch(changes, set(hooks.capabilities()) - {timeline_sync.CAPABILITY})
        _old_peer(user, cursor, timeline_sync.CAPABILITY)
        transaction.set_rollback(True)

    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert result["applied"] == len(changes), result
    proposal = GraphSuggestion.objects.get(rule=timeline_discovery.RULE)
    payload = suggestions.detail(case, user, proposal.local_id)
    account = Event.objects.get(pk=proposal.accepted_id).accounts.get()
    assert payload["accepted"]["href"].endswith(f"?event={account.event_id}") and account.event_id != old_event
    citation = payload["citations"][0]
    assert citation["anchor_id"] == account.anchor_id != original_anchor
    assert citation["quote"] == wording and f"anchor={account.anchor_id}" in citation["reader_href"]
    assert verify_anchor(account.anchor)["status"] == "resolved"

    UseGrant.objects.filter(acquisition__blob=version.blob, proceeding=case).update(status=UseGrant.Status.REVOKED)
    assert client.get(url).status_code == 404
    result_models = {"chronology.Event", "chronology.EventAccount", "chronology.EventLink"}
    results = [row for row in changes if row["model"] in result_models]
    assert all(timeline_result_sync.MARKER in row for row in results)
    refused = applier.apply_batch(results, default_user=user)
    assert not refused["applied"] and refused["skipped"] == len(results)
    assert not suggestions.visible_queue(case, user).filter(pk=proposal.pk).exists()


def test_reviewed_order_syncs_endpoint_and_result_identities(client, user):
    from caseorg_core.chronology.models import EventLink, EventRelation

    case = Proceeding.objects.get(code="C1")
    wording = "The valve opened after the pump stopped."
    version = ingest(user, text_pdf([[wording]]), "reviewed-order.pdf")
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        for description in ("The valve opened", "The pump stopped"):
            EventLink.objects.create(
                event=Event.objects.create(description=description, precision="unknown", created_by=user),
                proceeding=case,
            )
        timeline_discovery.discover(user, case, process(version))
        proposal = GraphSuggestion.objects.get(rule=timeline_discovery.RULE)
        url = f"/api/proceedings/C1/analysis/suggestions/{proposal.local_id}/review"
        result = client.post(url, {"revision": proposal.revision, "action": "accept"}, format="json")
        assert result.status_code == 200, result.content
        source_relation = EventRelation.objects.get(proceeding=case)
        changes = _batch(user, cursor, TIMELINE | {"chronology.EventRelation", "chronology.RelationSource"})
        transaction.set_rollback(True)

    result = applier.apply_batch(changes, default_user=user)
    assert result["applied"] == len(changes), result
    relation = EventRelation.objects.get(proceeding=case)
    assert relation.pk != source_relation.pk and relation.from_event_id != source_relation.from_event_id
    proposal = GraphSuggestion.objects.get(rule=timeline_discovery.RULE)
    detail = suggestions.detail(case, user, proposal.local_id)
    assert detail["accepted"]["id"] == relation.pk
    assert f"root=event:{relation.from_event_id}" in detail["accepted"]["href"]
    assert detail["citations"][0]["quote"] == relation.sources.get().anchor.quote == wording


def test_rereading_a_source_keeps_both_the_accepted_review_and_its_moved_account_on_sync(client, user):
    from caseorg_core.citations import recheck
    from caseorg_core.extraction import jobs

    case = Proceeding.objects.get(code="C1")
    wording = "The synthetic warehouse opened on May 9, 2026."
    version = ingest(user, text_pdf([[wording]]), "reread.pdf")
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        first = process(version)
        timeline_discovery.discover(user, case, first)
        proposal = GraphSuggestion.objects.get(rule=timeline_discovery.RULE)
        url = f"/api/proceedings/C1/analysis/suggestions/{proposal.local_id}"
        response = client.post(f"{url}/review", {"revision": proposal.revision, "action": "accept"}, format="json")
        assert response.status_code == 200, response.content
        created = response.json()["accepted"]
        second = jobs.retry(first)
        assert jobs.run_extraction(second.pk) == "ready"
        assert recheck.run(version.pk, second.pk)["followed"] == 1
        assert recheck.run(version.pk, second.pk)["followed"] == 0
        account = Event.objects.get(pk=created["id"]).accounts.get()
        assert account.anchor.run_id == second.pk
        assert proposal.citations.get().anchor.run_id == first.pk
        local = client.get(url).json()["accepted"]
        changes = _batch(user, cursor, TIMELINE)
        wire = [row for row in changes if row["model"] == "citations.Anchor"]
        assert len(wire) == 2
        assert all(row["fields"]["segments"][0]["block_id"] is None for row in wire)
        account_row, = [row for row in changes if row["model"] == "chronology.EventAccount"]
        assert set(account_row[timeline_result_sync.MARKER]["sources"]) == {row["uuid"] for row in wire}
        transaction.set_rollback(True)

    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert not result["integrity_alarms"], result["integrity_alarms"]
        assert not result["errors"], result["errors"]
        assert result["applied"] == len(changes), result
    assert local == created
    proposal = GraphSuggestion.objects.get(rule=timeline_discovery.RULE)
    account = Event.objects.get(pk=proposal.accepted_id).accounts.get()
    citation = proposal.citations.get()
    assert citation.anchor_id != account.anchor_id
    assert citation.anchor.quote == account.anchor.quote == wording
    assert citation.anchor.run.generation < account.anchor.run.generation
    assert client.get(url).json()["accepted"]["href"].endswith(f"?event={account.event_id}")
    UseGrant.objects.filter(acquisition__blob=version.blob, proceeding=case).update(status=UseGrant.Status.REVOKED)
    assert client.get(url).status_code == 404


def test_planned_event_survives_a_reread_but_unrelated_passages_cannot_supply_its_identity(user):
    from caseorg_core.citations import recheck
    from caseorg_core.extraction import jobs

    case = Proceeding.objects.get(code="C1")
    words = "The synthetic inspection happened."
    version = ingest(user, text_pdf([[words], [words]]), "inspection-again.pdf")
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        first = process(version)
        anchor = create_text_anchor(version=version, run=first, user=user,
                                    segments=[Segment(page=1, end=len(words))])
        proposal = create_proposal(user, case, kind=Proposal.Kind.EVENT, title="Record inspection",
                                   payload={"description": "Synthetic inspection", "date_start": "2026-05-08",
                                            "anchor_id": anchor.pk}, destination=policy.UI)
        proposal, _ = accept_proposal(proposal, user)
        created = serialize_proposal(user, proposal)["created_object_id"]
        second = jobs.retry(first)
        assert jobs.run_extraction(second.pk) == "ready"
        assert recheck.run(version.pk, second.pk)["followed"] == 1
        assert created and serialize_proposal(user, proposal)["created_object_id"] == created
        changes = _batch(user, cursor, PLANNING)
        transaction.set_rollback(True)

    for _ in range(2):
        result = applier.apply_batch(changes, default_user=user)
        assert result["applied"] == len(changes), result
    event = Event.objects.get(description="Synthetic inspection")
    proposal = Proposal.objects.get(kind=Proposal.Kind.EVENT, title="Record inspection")
    assert serialize_proposal(user, proposal)["created_object_id"] == str(event.pk)
    account = event.accounts.get()
    unrelated = create_text_anchor(version=version, user=user, run=account.anchor.run,
                                   segments=[Segment(page=2, end=len(words))])
    assert account.anchor.quote == unrelated.quote
    account.anchor = unrelated
    account.save(update_fields=["anchor"])
    assert not serialize_proposal(user, proposal)["created_object_id"]
