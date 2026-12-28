"""Grant and privilege changes made on the hub while a desktop was offline.

The desktop copy is reconstructed in a rolled-back transaction, as in ``test_review_sync``. Pushes go through
the real sync endpoint so the hub's audit entry is exercised.
"""

from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.ai.services.proposals import accept_proposal, reject_proposal
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.documents.models import UseGrant
from caseorg_core.review import policy
from caseorg_core.review.grants import approve, revoke
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_core.sync import applier, hooks, serializer
from caseorg_core.sync import client as sync_client
from caseorg_core.sync.identity import current_replica, uuid_for
from caseorg_core.sync.models import SyncCasePolicy, SyncConflict, SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import SPOKE, HubTransport
from caseorg_legal.analysis.models import ElementProposition, GraphSnapshot
from caseorg_legal.analysis.services import export_jobs, snapshots

from .models import EvidenceUse
from .services import scoped_uses
from .test_evidence_link_proposals import linkage, propose  # noqa: F401
from .test_review_sync import wire
from .tests import anchor, client, link, procs, source, user  # noqa: F401

pytestmark = pytest.mark.django_db

PUSH = "https://hub.example/api/sync/v1/push"
SOURCE_TEXT = ("The approval request", "The request is pending.", "EV-8001")


def offline_acceptance(user, linkage, **edited):  # noqa: F811
    """A desktop pairs, then accepts the review while offline. Returns (proposal, device, token, cursor, rows)."""
    proposal = propose(user, linkage)
    device, token = SyncDevice.mint("Offline desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        accepted, result = accept_proposal(proposal, user, edited_payload=edited or None)
        rows = [wire(EvidenceUse.objects.get(pk=result["id"])), wire(accepted)]
        transaction.set_rollback(True)
    proposal.refresh_from_db()
    return proposal, device, token, cursor, rows


def push(token, rows, cursor):
    status, body = HubTransport().request_json(
        "POST", PUSH, token=token, body={"last_pulled_cursor": cursor, "changes": rows},
    )
    assert status == 200, body
    return body


def grant_of(linkage):  # noqa: F811
    case, _, _, acquisition = linkage
    return UseGrant.objects.get(acquisition=acquisition, proceeding=case)


def assert_refused(body, proposal, case, device):
    assert body["applied"] == 0 and len(body["errors"]) == 2 and not body["conflicts"], body
    text = repr(body)
    assert not any(fragment in text for fragment in SOURCE_TEXT), body
    assert not EvidenceUse.objects.filter(proceeding=case).exists()
    proposal.refresh_from_db()
    assert proposal.status == "pending" and not proposal.created_object_id
    assert not SyncConflict.objects.filter(device=device).exists()


def test_revoked_on_hub_refuses_offline_acceptance_and_records_refusal(user, linkage):  # noqa: F811
    case = linkage[0]
    proposal, device, token, cursor, rows = offline_acceptance(user, linkage)
    revoke(grant_of(linkage), reason="Synthetic withdrawal", user=user)
    audited = AuditEvent.objects.filter(action=actions.SYNC_PUSH_RECEIVED, target_id=str(device.pk))
    for _ in range(2):  # the desktop requeues refused rows and retries on its next sync
        assert_refused(push(token, rows, cursor), proposal, case, device)
    entry = audited.get()  # the same refused rows are recorded once, not every round
    assert entry.detail["errors"] == 2 and entry.detail["applied"] == 0 and entry.detail["refused"]
    assert not any(fragment in repr(entry.detail) for fragment in SOURCE_TEXT)

    # A different refused set is recorded again.
    body = push(token, rows[1:], cursor)
    assert body["applied"] == 0 and len(body["errors"]) == 1, body
    assert audited.count() == 2
    assert audited.order_by("-pk").first().detail["refused"] != entry.detail["refused"]


def test_privilege_set_on_hub_holds_back_offline_acceptance(user, linkage):  # noqa: F811
    case, _, _, acquisition = linkage
    proposal, device, token, cursor, rows = offline_acceptance(user, linkage, role="supports")
    assess_privilege(user, case, acquisition)
    assert_refused(push(token, rows, cursor), proposal, case, device)


def test_privileged_sync_opt_in_matches_a_review_made_on_the_hub(user, linkage):  # noqa: F811
    """Privilege is the owner's "not for court" tag. It never hides the item from the owner's own case work,
    so a case that allows privileged sync accepts the same review the hub itself would accept, and court-facing
    destinations still refuse it."""
    case, _, _, acquisition = linkage
    proposal, device, token, cursor, rows = offline_acceptance(user, linkage, role="supports")
    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(case), allow_privileged_sync=True)
    assess_privilege(user, case, acquisition)
    with transaction.atomic():
        accept_proposal(proposal, user, edited_payload={"role": "supports"})  # the hub would allow it too
        transaction.set_rollback(True)
    proposal.refresh_from_db()
    body = push(token, rows, cursor)
    assert body["applied"] == 2 and not body["errors"], body
    use = scoped_uses(case).get()
    ui = policy.decide(user, case, version=use.anchor.version, acquisition=use.acquisition, destination=policy.UI)
    assert ui.allowed and policy.PRIVILEGE_ASSERTED in ui.flags
    for destination in (policy.EXPORT_SHARED, policy.HOSTED_AI):
        assert not policy.decide(user, case, version=use.anchor.version, acquisition=use.acquisition,
                                 destination=destination).allowed


def assess_privilege(user, case, acquisition):  # noqa: F811
    PrivilegeAssessment.objects.create(
        item=acquisition.evidence_item, proceeding=case, state=PrivilegeAssessment.State.ASSERTED,
        grounds=[PrivilegeAssessment.Ground.LITIGATION], reviewer=user, reviewed_at=timezone.now(),
    )


def test_revoke_then_regrant_accepts_only_under_current_grant(user, linkage):  # noqa: F811
    case = linkage[0]
    proposal, device, token, cursor, rows = offline_acceptance(user, linkage, role="supports")
    grant = grant_of(linkage)
    revoke(grant, reason="Synthetic withdrawal", user=user)
    assert_refused(push(token, rows, cursor), proposal, case, device)

    approve(grant, reason="Synthetic re-approval", user=user)
    revoke(grant, reason="Synthetic second withdrawal", user=user)
    assert_refused(push(token, rows, cursor), proposal, case, device)

    approve(grant, reason="Synthetic re-approval", user=user)
    with CaptureQueriesContext(connection) as queries:
        body = push(token, rows, cursor)
    locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"] and UseGrant._meta.db_table in q["sql"]]
    assert len(locks) >= 2, "both the use and its review recheck the grant under the revocation's row lock"
    assert body["applied"] == 2 and not body["errors"] and not body["conflicts"], body
    proposal.refresh_from_db()
    use = scoped_uses(case).get()
    assert proposal.status == "accepted" and proposal.created_object_id
    assert use.direction == "supports"


CHANGES = "https://hub.example/api/sync/v1/changes"
NEWEST = "evidence-link-basis-v1"


def pull(token, since, capabilities):
    query = urlencode({"since": since, "limit": 500, "capabilities": ",".join(capabilities)})
    return HubTransport().request_json("GET", f"{CHANGES}?{query}", token=token)


def older_desktop_pull(owner, since):
    """The real desktop client with the newest review capability withheld, as in evidence_linking_sync.py."""
    _, token = SyncDevice.mint("Older desktop", SPOKE, owner)
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=current_replica().uuid,
                                   device_token=token, last_cursor=since)
    older = [key for key in hooks.capabilities() if key != NEWEST]
    with patch.object(hooks, "capabilities", return_value=older):
        result = sync_client.pull_once(user=owner, transport=HubTransport())
    return result, peer


@pytest.mark.parametrize("hub_change", ["reject", "revoke", "both"])
def test_older_desktop_pauses_then_applies_hub_decision_after_upgrade(user, linkage, hub_change):  # noqa: F811
    case = linkage[0]
    proposal, device, token, cursor, rows = offline_acceptance(user, linkage, role="supports")
    grant = grant_of(linkage)
    if hub_change in ("reject", "both"):
        reject_proposal(proposal, user)
    if hub_change in ("revoke", "both"):
        revoke(grant, reason="Synthetic withdrawal", user=user)
    paused = hub_change == "reject"
    older = [key for key in hooks.capabilities() if key != NEWEST]

    status, body = pull(token, cursor, older)
    device.refresh_from_db()
    if paused:
        assert status == 409 and body["code"] == "update_desktop", body
        assert device.last_cursor < cursor, "the hub keeps the blocked cursor"
        result, peer = older_desktop_pull(user, cursor)
        peer.refresh_from_db()
        assert result["status"] == SyncPeer.Status.PAUSED_UPDATE_DESKTOP, result
        assert (peer.status, peer.last_cursor) == (SyncPeer.Status.PAUSED_UPDATE_DESKTOP, cursor)
    else:
        # After revocation the hub withholds the review itself, so nothing needs the newer capability.
        assert status == 200, body
    status, batch = pull(token, cursor, hooks.capabilities())
    assert status == 200, batch
    pulled = {change["uuid"] for change in batch["changes"]}
    assert (str(uuid_for(proposal)) in pulled) == (hub_change == "reject")
    assert not any(fragment in repr(batch) for fragment in SOURCE_TEXT[:2])

    with transaction.atomic():  # the desktop's own copy, then the upgraded pull
        UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.APPROVED)
        assert not applier.apply_batch(rows, default_user=user)["errors"]
        assert scoped_uses(case).count() == 1
        summary = applier.apply_batch(batch["changes"], default_user=user)
        assert not summary["errors"] and not summary["integrity_alarms"], summary
        assert not scoped_uses(case).exists()
        use = EvidenceUse.objects.get(proceeding=case)
        assert (use.review_status == EvidenceUse.ReviewStatus.CONFLICT) == (hub_change == "reject")
        transaction.set_rollback(True)


def test_pulled_revocation_drops_cached_derived_views(user, client, linkage, monkeypatch,  # noqa: F811
                                                      django_capture_on_commit_callbacks):
    monkeypatch.setattr(export_jobs, "enqueue", export_jobs.freeze)
    monkeypatch.setattr(export_jobs, "_render", lambda data, formats=None: [
        ("snapshot.json", "application/json", snapshots.canonical(data))])
    case, fact, _, _ = linkage
    proposal = propose(user, linkage)
    accept_proposal(proposal, user, edited_payload={"role": "supports"})
    ElementProposition.objects.create(claim=ClaimIssue.objects.get(proceeding=case, local_id="A2"),
                                      proposition=fact, created_by=user)
    assert link(client, claim="A2", anchor_id=anchor(client), direction="supports").status_code == 201
    exports = "/api/proceedings/C1/analysis/exports"
    with django_capture_on_commit_callbacks(execute=True):
        prepared = client.post(exports, {"kind": "matrix", "audience": "private",
                                         "scope": {"kind": "claim", "id": "A2"}}, format="json")
    assert prepared.status_code == 202, prepared.content
    export = f"{exports}/{prepared.json()['local_id']}"

    def views():
        brief = client.get("/api/proceedings/C1/claims/A2/brief").json()
        matrix = client.get("/api/proceedings/C1/analysis/issue-matrix", {"claim": "A2"}).json()
        return brief, matrix, client.get(export), scoped_uses(case, proposition=fact).count()

    device, token = SyncDevice.mint("Desktop with cached views", uuid4(), user)
    cursor = serializer.latest_cursor()
    grant = grant_of(linkage)
    revoke(grant, reason="Synthetic withdrawal", user=user)
    status, batch = pull(token, cursor, hooks.capabilities())
    assert status == 200, batch

    with transaction.atomic():
        UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.APPROVED)  # the desktop before pull
        brief, matrix, frozen, linked = views()
        assert brief["evidence_uses"] and linked == 1 and frozen.status_code == 200, frozen.content
        records = GraphSnapshot.objects.get().data["revisions"]["records"]
        assert any(record["kind"] == "evidence_use" for record in records)
        assert "The approval request" in repr(matrix)
        summary = applier.apply_batch(batch["changes"], default_user=user)
        assert not summary["errors"] and not summary["integrity_alarms"], summary
        brief, matrix, frozen, linked = views()
        assert brief["evidence_uses"] == [] and linked == 0
        assert frozen.status_code == 409 and client.get(exports).json() == []
        for view in (brief, matrix, frozen.content):
            assert "The approval request" not in repr(view)
        transaction.set_rollback(True)


def _deadlock(exc):
    from psycopg import errors

    return isinstance(getattr(exc, "__cause__", None), errors.DeadlockDetected)


def _run(work, retries):
    """One thread on its own database connection. A deadlock victim retries its whole transaction."""
    from django.db import OperationalError, connections

    try:
        for attempt in range(3):
            try:
                return work()
            except OperationalError as exc:
                if not _deadlock(exc) or attempt == 2:
                    raise
                retries.append(exc)
    finally:
        connections.close_all()


@pytest.mark.django_db(transaction=True)
def test_concurrent_push_and_revocation_have_one_of_two_outcomes(user, linkage):  # noqa: F811
    """A pushed offline acceptance and a hub revocation race on two connections."""
    import threading
    import time

    from caseorg_core.sync import push as sync_push
    from caseorg_legal.analysis.models import FactualProposition

    case, _, anchor_id, acquisition = linkage
    grant = grant_of(linkage)
    retries, outcomes = [], []
    orders = ["accept_first", "revoke_first", "race"] * 3
    for index, order in enumerate(orders):
        if UseGrant.objects.get(pk=grant.pk).status != UseGrant.Status.APPROVED:
            approve(grant, reason="Synthetic re-approval", user=user)
        fact = FactualProposition.objects.create(
            proceeding=case, local_id=f"P-R{index}", text=f"Race {index}.", created_by=user,
        )
        proposal = propose(user, (case, fact, anchor_id, acquisition))
        device, _ = SyncDevice.mint(f"Racing desktop {index}", uuid4(), user)
        cursor = serializer.latest_cursor()
        with transaction.atomic():
            accepted, result = accept_proposal(proposal, user, edited_payload={"role": "supports"})
            rows = [wire(EvidenceUse.objects.get(pk=result["id"])), wire(accepted)]
            transaction.set_rollback(True)

        barrier, errors, results = threading.Barrier(2, timeout=30), [], {}

        def hold(first):
            # The first side commits a moment after the second starts, so the second waits on its row lock.
            if order == first:
                barrier.wait()
                time.sleep(0.3)

        def accept_side():
            def work():
                with transaction.atomic():
                    if order in ("revoke_first", "race"):
                        barrier.wait()
                    results["push"] = sync_push.receive(device, rows, cursor)
                    hold("accept_first")
            _run(work, retries)

        def revoke_side():
            def work():
                with transaction.atomic():
                    if order in ("accept_first", "race"):
                        barrier.wait()
                    revoke(UseGrant.objects.get(pk=grant.pk), reason="Synthetic race", user=user)
                    hold("revoke_first")
            _run(work, retries)

        def guarded(fn):
            def run():
                try:
                    fn()
                except BaseException as exc:  # reported in the main thread
                    errors.append(exc)
                    barrier.abort()
            return run

        threads = [threading.Thread(target=guarded(accept_side)), threading.Thread(target=guarded(revoke_side))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        assert not any(thread.is_alive() for thread in threads), f"{order}: a transaction never finished"
        assert not errors, (order, errors)

        proposal.refresh_from_db()
        assert UseGrant.objects.get(pk=grant.pk).status == UseGrant.Status.REVOKED
        uses = EvidenceUse.objects.filter(proceeding=case, proposition=fact)
        # Never an active use under a revoked grant.
        assert not scoped_uses(case, proposition=fact).exists()
        if proposal.status == "accepted":
            outcome = "accepted_then_revoked"
            assert results["push"]["applied"] == 2 and not results["push"]["errors"], results
            assert uses.count() == 1 and proposal.created_object_id
            use = uses.get()
            assert not policy.decide(user, case, version=use.anchor.version, acquisition=use.acquisition,
                                     destination=policy.UI).allowed
        else:
            outcome = "refused"
            assert proposal.status == "pending" and not uses.exists()
            assert results["push"]["applied"] == 0 and len(results["push"]["errors"]) == 2, results
        if order == "accept_first":
            assert outcome == "accepted_then_revoked"
        elif order == "revoke_first":
            assert outcome == "refused"
        outcomes.append((order, outcome))
    print("OUTCOMES", outcomes, "DEADLOCK_RETRIES", len(retries))
