"""Two separately created links at one passage and target: a person merges them or keeps both. Synthetic data."""

from uuid import uuid4

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.ai.models import Proposal
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import ClaimIssue
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.review.grants import revoke
from caseorg_core.sync import applier, conflicts, hooks, push, registry, serializer
from caseorg_core.sync.identity import pk_for_uuid, uuid_for
from caseorg_core.sync.models import SyncChange, SyncConflict, SyncDevice
from caseorg_core.sync.rows import UuidCache, encode_row
from caseorg_legal.arguments.models import Argument, ArgumentEvidence, EvidenceUse
from caseorg_legal.arguments.test_evidence_link_proposals import linkage  # noqa: F401
from caseorg_legal.arguments.tests import anchor, client, procs, source, user  # noqa: F401
from caseorg_legal.binders.models import Binder, BinderEdition

from .models import GraphSnapshot
from .services import link_duplicates
from .services.link_reconciliation import KEPT_SEPARATE, MERGED

pytestmark = pytest.mark.django_db

URL = "/api/settings/sync/conflicts"


@pytest.fixture
def pair(user, client, linkage):  # noqa: F811
    """An older reviewed link and a later draft one at the same passage (as two copies made them)."""
    case, fact, anchor_id, acquisition = linkage
    common = {"proceeding": case, "proposition": fact, "evidence_item": acquisition.evidence_item,
              "acquisition": acquisition, "author": user, "direction": "supports"}
    first = EvidenceUse.objects.create(anchor_id=anchor_id, explanation="Shows the request",
                                       review_status=EvidenceUse.ReviewStatus.REVIEWED, **common)
    second = EvidenceUse.objects.create(anchor_id=anchor(client), explanation="", **common)
    return first, second


def _listed(client):  # noqa: F811
    response = client.get(URL)
    assert response.status_code == 200, response.content
    return [c for c in response.json()["conflicts"] if c["kind"] == "duplicate_link"]


def _resolve(client, row, choice):  # noqa: F811
    return client.post(f"{URL}/{row['id']}/resolve",
                       {"choice": choice, "review_token": row["linked_review"]["token"]}, format="json")


def _citing_argument(user, use):  # noqa: F811
    claim = ClaimIssue.objects.filter(proceeding=use.proceeding).first() or ClaimIssue.objects.create(
        proceeding=use.proceeding, local_id="A9", title="Synthetic claim")
    argument = Argument.objects.create(proceeding=use.proceeding, claim=claim, side="ours", title="Synthetic",
                                       author=user)
    return ArgumentEvidence.objects.create(argument=argument, evidence_use=use, role="supports")


def test_same_link_merges_into_the_older_use_keeping_citations_and_history(user, client, pair):  # noqa: F811
    first, second = pair
    cited = _citing_argument(user, second)
    review = Proposal.objects.create(
        proceeding=second.proceeding, kind=Proposal.Kind.EVIDENCE_USE, status=Proposal.Status.ACCEPTED,
        title="Synthetic review", payload={}, created_by=user, created_object_type=EvidenceUse._meta.label,
        created_object_id=str(uuid_for(second)),
    )
    rows = _listed(client)
    assert len(rows) == 1
    row = rows[0]
    assert row["changed_fields"] == [] and row["can_apply_desktop"] is False  # only the linked choice applies
    linked = row["linked_review"]
    assert linked["kind"] == "duplicate_link" and linked["evidence_label"] == "EV-8001"
    assert linked["target"] == "proposition P-1709" and linked["merge_problem"] is None
    assert [link["citations"] for link in linked["links"]] == [0, 1]
    assert len(_listed(client)) == 1  # listing again records nothing new

    response = _resolve(client, row, "apply_desktop")
    assert response.status_code == 200, response.content
    assert not EvidenceUse.objects.filter(pk=second.pk).exists()
    cited.refresh_from_db()
    review.refresh_from_db()
    first.refresh_from_db()
    assert cited.evidence_use_id == first.pk and review.created_object_id == str(uuid_for(first))
    assert first.explanation == "Shows the request" and first.review_status == EvidenceUse.ReviewStatus.REVIEWED
    merged = AuditEvent.objects.get(action=MERGED)
    assert merged.detail["kept"] == str(uuid_for(first)) and merged.detail["removed_link"]["pk"] == second.pk
    assert AuditEvent.objects.filter(action="sync.conflict_resolved", detail__kind="duplicate_link").exists()
    assert _listed(client) == []


def test_keep_both_is_recorded_once_and_closes_the_pair_on_another_copy(user, client, pair):  # noqa: F811
    first, second = pair
    row, = _listed(client)
    assert _resolve(client, row, "keep_server").status_code == 200
    assert EvidenceUse.objects.filter(pk__in=[first.pk, second.pk]).count() == 2
    event = AuditEvent.objects.get(action=KEPT_SEPARATE)
    assert event.detail["uses"] == sorted([str(uuid_for(first)), str(uuid_for(second))])
    assert _listed(client) == []
    # Another copy recorded the same pair before the synced decision reached it: its record closes.
    other = SyncConflict.objects.create(
        table_name=EvidenceUse._meta.db_table, model_label=EvidenceUse._meta.label, row_uuid=uuid_for(second),
        op="U", changed_fields=[f"same_link:{uuid_for(first)}"],
    )
    conflicts.refresh()
    other.refresh_from_db()
    assert other.status == SyncConflict.Status.KEEP_SERVER and other.resolved_by is None


def test_a_merge_made_on_another_copy_closes_the_local_record(user, client, pair):  # noqa: F811
    first, second = pair
    row, = _listed(client)
    second.delete()  # the other copy's merge arrives as an ordinary delete
    conflicts.refresh()
    assert SyncConflict.objects.get(pk=row["id"]).status == SyncConflict.Status.APPLY_DESKTOP


def test_different_directions_or_notes_cannot_merge_but_can_be_kept(user, client, pair):  # noqa: F811
    first, second = pair
    row, = _listed(client)
    EvidenceUse.objects.filter(pk=second.pk).update(direction="contradicts")
    stale = _resolve(client, row, "apply_desktop")
    assert stale.status_code == 400 and "changed" in stale.json()["detail"]

    row, = _listed(client)  # the refreshed snapshot
    assert "different directions" in row["linked_review"]["merge_problem"]
    refused = _resolve(client, row, "apply_desktop")
    assert refused.status_code == 400 and "different directions" in refused.json()["detail"]
    assert EvidenceUse.objects.filter(pk=second.pk).exists()

    EvidenceUse.objects.filter(pk=second.pk).update(direction="supports", explanation="Another note")
    row, = _listed(client)
    assert "different notes" in row["linked_review"]["merge_problem"]
    assert _resolve(client, row, "keep_server").status_code == 200


def test_loss_of_clearance_hides_the_pair_and_blocks_both_choices(user, client, linkage, pair):  # noqa: F811
    case, _, _, acquisition = linkage
    row, = _listed(client)
    revoke(UseGrant.objects.get(acquisition=acquisition, proceeding=case), reason="Synthetic change", user=user)
    hidden = [c for c in client.get(URL).json()["conflicts"] if c["id"] == row["id"]]
    assert not hidden or (hidden[0]["withheld"] and hidden[0]["linked_review"] is None
                          and not hidden[0]["desktop_fields"])
    for choice in ("apply_desktop", "keep_server"):
        assert _resolve(client, row, choice).status_code == 400
    assert EvidenceUse.objects.filter(pk__in=[u.pk for u in pair]).count() == 2
    assert not AuditEvent.objects.filter(action__in=[MERGED, KEPT_SEPARATE]).exists()


def test_is_duplicate_ignores_ordinary_and_deferred_records():
    plain = SyncConflict(table_name=EvidenceUse._meta.db_table, op="U", changed_fields=["direction"])
    deferred = SyncConflict(table_name=EvidenceUse._meta.db_table, op="D", changed_fields=["depends:x.Y"])
    assert not link_duplicates.is_duplicate(plain) and not link_duplicates.is_duplicate(deferred)


def _export(user, use, *, status=GraphSnapshot.Status.READY, edition=None, local_id="EX7"):  # noqa: F811
    records = [{"kind": "evidence_use", "id": use.pk, "revision": None}, {"kind": "anchor", "id": use.anchor_id}]
    return GraphSnapshot.objects.create(
        proceeding=use.proceeding, local_id=local_id, title="Synthetic chronology", kind="chronology",
        audience="private", binder_edition=edition, status=status, created_by=user, frozen_at=timezone.now(),
        data={"revisions": {"inputs_sha256": "", "records": records}}, data_sha256="0" * 64,
    )


def _frozen_edition(user, case):  # noqa: F811
    binder = Binder.objects.create(proceeding=case, title="Trial record")
    return BinderEdition.objects.create(binder=binder, number=2, status=BinderEdition.Status.FROZEN,
                                        frozen_at=timezone.now(), frozen_by=user, manifest={"leaves": []},
                                        manifest_sha256="2" * 64)


@pytest.mark.parametrize("for_binder", [False, True], ids=["frozen-export", "frozen-binder-edition-export"])
def test_a_frozen_export_citing_the_newer_link_blocks_the_merge_not_keep_both(user, client, pair, for_binder):  # noqa: F811
    first, second = pair
    edition = _frozen_edition(user, second.proceeding) if for_binder else None
    _export(user, second, edition=edition)
    row, = _listed(client)
    problem = row["linked_review"]["merge_problem"]
    assert "frozen export EX7 (“Synthetic chronology”)" in problem
    assert ("edition 2 of the binder “Trial record”" in problem) is for_binder
    assert [(o["key"], o["allowed"], o["reason"]) for o in row["choices"]] == [
        ("merge", False, problem), ("keep_both", True, "")]
    refused = _resolve(client, row, "apply_desktop")
    assert refused.status_code == 400 and refused.json()["detail"] == problem
    assert EvidenceUse.objects.filter(pk=second.pk).exists()
    assert _resolve(client, row, "keep_server").status_code == 200


def test_only_frozen_records_citing_the_newer_link_block_a_merge(user, client, pair):  # noqa: F811
    first, second = pair
    _export(user, first, local_id="EX8")  # the kept link may be cited: it is never deleted
    _export(user, second, status=GraphSnapshot.Status.FAILED, local_id="EX9")  # a failed export froze nothing
    row, = _listed(client)
    assert row["linked_review"]["merge_problem"] is None
    assert _resolve(client, row, "apply_desktop").status_code == 200


def test_an_immutable_record_citing_the_newer_link_blocks_the_merge(user, client, pair, monkeypatch):  # noqa: F811
    first, second = pair
    _citing_argument(user, second)
    # No immutable model cites a use today (filed pleadings cite paragraphs and anchors, never uses); the rule
    # follows the sync registry, as cases.merge does, so a future append-only citation is covered.
    monkeypatch.setitem(registry.REGISTRY, ArgumentEvidence._meta.label, registry.IMMUTABLE)
    row, = _listed(client)
    assert "cited by a argument evidence that can never be changed" in row["linked_review"]["merge_problem"]
    assert _resolve(client, row, "apply_desktop").status_code == 400
    assert ArgumentEvidence.objects.get().evidence_use_id == second.pk


def test_no_record_citing_a_use_is_immutable_today():
    cited_by = {rel.related_model._meta.label for rel in EvidenceUse._meta.related_objects}
    assert not {label for label in cited_by if registry.REGISTRY.get(label) == registry.IMMUTABLE}


def _more_uses(user, use, start, count):  # noqa: F811
    """``count`` other links to the same target and source version, each at a different passage."""
    base = Anchor.objects.get(pk=use.anchor_id)
    for n in range(start, start + count):
        anchor = Anchor.objects.create(
            version=base.version, run=base.run, rendition=base.rendition, kind=base.kind, segments=base.segments,
            page_start=base.page_start, page_end=base.page_end, quote=f"Synthetic passage {n}",
            quote_sha256=f"{n:064d}", origin=base.origin, created_by=user,
        )
        EvidenceUse.objects.create(proceeding=use.proceeding, proposition=use.proposition, anchor=anchor,
                                   evidence_item=use.evidence_item, acquisition=use.acquisition, author=user,
                                   direction="context")


def test_refresh_query_count_does_not_grow_with_the_number_of_uses(user, client, pair):  # noqa: F811
    first, _ = pair
    link_duplicates.record_pending()  # the pair is recorded once; later refreshes only compare
    counts = []
    for start, extra in ((0, 20), (20, 180)):  # about 200 uses in the case on the second run
        _more_uses(user, first, start, extra)
        with CaptureQueriesContext(connection) as queries:
            link_duplicates.record_pending()
        counts.append(len(queries))
    assert EvidenceUse.objects.count() == 202
    assert SyncConflict.objects.filter(status="pending").count() == 1
    assert counts[0] == counts[1] and counts[1] <= 15, counts


# ------------------------------------------------------------------ a pulled link waiting for the server's decision

def _wire(obj, op="U"):
    out = {"seq": 1, "op": op, "table": obj._meta.db_table, "model": obj._meta.label, "uuid": str(uuid_for(obj))}
    if op != "D":
        out["fields"] = encode_row(obj, UuidCache())
    return out


@pytest.fixture
def held(user, client, linkage):  # noqa: F811
    """One local link, and the server's separately made link at the same passage with a citation, as wire rows."""
    case, fact, anchor_id, acquisition = linkage
    first = EvidenceUse.objects.create(proceeding=case, proposition=fact, evidence_item=acquisition.evidence_item,
                                       acquisition=acquisition, author=user, direction="supports",
                                       anchor_id=anchor_id, review_status=EvidenceUse.ReviewStatus.REVIEWED)
    other_anchor = anchor(client)  # already on this copy: the same passage under another anchor
    claim = ClaimIssue.objects.filter(proceeding=case).first()
    argument = Argument.objects.create(proceeding=case, claim=claim, side="ours", title="Synthetic", author=user)
    with transaction.atomic():
        second = EvidenceUse.objects.create(
            proceeding=case, proposition=fact, evidence_item=acquisition.evidence_item, acquisition=acquisition,
            author=user, direction="supports", anchor_id=other_anchor, explanation="From the server",
            review_status=EvidenceUse.ReviewStatus.REVIEWED)
        cited = ArgumentEvidence.objects.create(argument=argument, evidence_use=second, role="supports")
        rows = [_wire(second), {**_wire(cited), "seq": 2}]
        transaction.set_rollback(True)
    return first, rows


def _keep_both(user, first, second_uuid):  # noqa: F811
    from caseorg_core import audit

    assert audit.record(user, KEPT_SEPARATE, target=first, proceeding=first.proceeding,
                        detail={"uses": sorted([str(uuid_for(first)), str(second_uuid)])})


def _waiting(uid):
    return SyncConflict.objects.filter(row_uuid=uid, changed_fields__0__startswith=link_duplicates.WAITING)


def test_pulled_link_waits_aside_then_keep_both_releases_it_on_a_later_pull(user, client, held):  # noqa: F811
    first, rows = held
    uid = rows[0]["uuid"]
    summary = applier.apply_batch(rows, default_user=user)
    assert summary["integrity_alarms"] == [] and summary["errors"] == [] and summary["applied"] == 2, summary
    second = EvidenceUse.objects.get(pk=pk_for_uuid(EvidenceUse, uid))
    assert second.review_status == EvidenceUse.ReviewStatus.CONFLICT  # out of active evidence while it waits
    assert ArgumentEvidence.objects.get().evidence_use_id == second.pk  # a citation arriving with it resolves
    record = _waiting(uid).get(status="pending")
    assert record.desktop_fields == {"review_status": "reviewed"} and record.server_fields == {}

    shown = [c for c in client.get(URL).json()["conflicts"] if c["id"] == record.pk]
    assert shown[0]["kind"] == "waiting_link" and shown[0]["linked_review"]["kind"] == "waiting_link"
    assert client.post(f"{URL}/{record.pk}/resolve", {"choice": "keep_server", "review_token": "x"},
                       format="json").status_code == 400
    assert _listed(client) == []  # a waiting link is not a pair to decide on this copy

    assert hooks.pull_replays() and link_duplicates.release_waiting(user) == 0  # no decision yet: still held
    _keep_both(user, first, uid)  # the server's decision arrives on a later page
    assert link_duplicates.release_waiting(user) == 1
    assert link_duplicates.release_waiting(user) == 0  # idempotent
    second.refresh_from_db()
    record.refresh_from_db()
    assert second.review_status == EvidenceUse.ReviewStatus.REVIEWED and record.status == "keep_server"
    assert not SyncChange.objects.filter(row_uuid=uid).exists()  # a pulled row: never sent back
    assert _listed(client) == []  # kept both: the pair is not offered again


def test_keep_both_arriving_first_lets_the_link_in_directly(user, held):  # noqa: F811
    first, rows = held
    _keep_both(user, first, rows[0]["uuid"])
    summary = applier.apply_batch(rows, default_user=user)
    assert summary["integrity_alarms"] == [] and summary["applied"] == 2, summary
    use = EvidenceUse.objects.get(pk=pk_for_uuid(EvidenceUse, rows[0]["uuid"]))
    assert use.review_status == EvidenceUse.ReviewStatus.REVIEWED and not _waiting(rows[0]["uuid"]).exists()


def test_a_held_link_stays_held_through_server_updates_and_closes_when_deleted(user, held):  # noqa: F811
    first, rows = held
    uid = rows[0]["uuid"]
    applier.apply_batch(rows[:1], default_user=user)
    update = {**rows[0], "fields": {**rows[0]["fields"], "review_status": "draft", "explanation": "Edited"}}
    assert applier.apply_batch([update], default_user=user)["integrity_alarms"] == []
    use = EvidenceUse.objects.get(pk=pk_for_uuid(EvidenceUse, uid))
    assert use.review_status == "conflict" and use.explanation == "Edited"
    assert _waiting(uid).get().desktop_fields == {"review_status": "draft"}
    # The server merged the pair (or deleted the link): the delete arrives and the record closes without replay.
    gone = {"seq": 3, "op": "D", "table": rows[0]["table"], "model": rows[0]["model"], "uuid": uid}
    assert applier.apply_batch([gone], default_user=user)["errors"] == []
    _keep_both(user, first, uid)
    assert link_duplicates.release_waiting(user) == 0
    assert _waiting(uid).get().status == "keep_server" and not EvidenceUse.objects.filter(pk=use.pk).exists()


def test_a_held_link_stays_held_and_hidden_without_clearance(user, client, linkage, held):  # noqa: F811
    case, _, _, acquisition = linkage
    first, rows = held
    uid = rows[0]["uuid"]
    applier.apply_batch(rows[:1], default_user=user)
    _keep_both(user, first, uid)
    revoke(UseGrant.objects.get(acquisition=acquisition, proceeding=case), reason="Synthetic change", user=user)
    assert link_duplicates.release_waiting(user) == 0
    assert EvidenceUse.objects.get(pk=pk_for_uuid(EvidenceUse, uid)).review_status == "conflict"
    record = _waiting(uid).get(status="pending")
    shown, = [c for c in client.get(URL).json()["conflicts"] if c["id"] == record.pk]
    assert shown["withheld"] and shown["linked_review"] is None and shown["desktop_fields"] == {}


def test_a_pushed_link_at_a_linked_passage_is_refused_in_plain_words_until_keep_both(user, held):  # noqa: F811
    first, rows = held
    device, _ = SyncDevice.mint("Synthetic desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    refused = push.receive(device, rows[:1], cursor)
    assert [a["detail"] for a in refused["integrity_alarms"]] == [
        "Two links to the same passage need a decision in Settings › Sync on the server (merge them, or keep both)."]
    assert not EvidenceUse.objects.filter(pk=pk_for_uuid(EvidenceUse, rows[0]["uuid"]) or 0).exists()
    _keep_both(user, first, rows[0]["uuid"])
    accepted = push.receive(device, rows[:1], cursor)  # the desktop's retry on its next sync
    assert accepted["integrity_alarms"] == [] and accepted["applied"] == 1, accepted
