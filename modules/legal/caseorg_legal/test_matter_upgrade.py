"""A populated Legal upgrade preserves court records, source identities and legacy writers."""

from io import BytesIO
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue, Party, PleadingVersion, Proceeding, ProceedingParty
from caseorg_core.chronology.models import Event, EventAccount
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope, vault
from caseorg_core.documents.fixtures import text_pdf
from caseorg_core.documents.intake import import_file
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.rows import UuidCache, encode_row
from caseorg_core.workspaces.models import Matter
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.binders import editions, freezing
from caseorg_legal.binders.models import Binder


def existing_records(case):
    user = get_user_model().objects.create(username="synthetic-analyst")
    party = Party.objects.create(name="Synthetic claimant", kind=Party.Kind.PERSON)
    author = ProceedingParty.objects.create(
        proceeding=case, party=party, role=ProceedingParty.Role.PLAINTIFF, side=ProceedingParty.Side.OURS,
    )
    filing = PleadingVersion.objects.create(
        proceeding=case, author=author, doc_type=PleadingVersion.DocType.PETITION,
        title="Synthetic filing", status=PleadingVersion.Status.FILED,
    )
    original = text_pdf([["Synthetic procurement record"]])
    imported = import_file(
        user=user, stream=BytesIO(original), filename="notice.pdf", proceeding=case,
        request_id="synthetic-workspace-upgrade", synthetic=True,
    )
    version, acquisition = imported.version, imported.acquisition
    grant = acquisition.grants.get(proceeding=case)
    scope.require_version(case, version)
    anchor = Anchor.objects.create(
        version=version, kind=Anchor.Kind.PAGES, page_start=1, page_end=1, created_by=user,
    )
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Date in the notice")
    use = EvidenceUse.objects.create(
        proceeding=case, claim=claim, evidence_item=version.evidence_item, acquisition=acquisition,
        anchor=anchor, author=user, direction=EvidenceUse.Direction.SUPPORTS,
    )
    event = Event.objects.create(precision="unknown", description="Notice published", created_by=user)
    account = EventAccount.objects.create(
        event=event, proceeding=case, precision="unknown", evidence_use=use, created_by=user,
    )
    binder = Binder.objects.create(proceeding=case, title="Synthetic binder", created_by=user)
    edition = editions.new_edition(binder)
    leaf, = editions.add_leaves(edition, volume=1, tab="1", leaf_start=1, version=version, page_start=1)
    frozen = freezing.freeze(edition, user)
    return version, [case, filing, version.blob, version, acquisition, grant, anchor, use, account, leaf, frozen]


def record_values(records):
    return [type(row)._base_manager.filter(pk=row.pk).values().get() for row in records]


@pytest.mark.django_db(transaction=True)
def test_existing_case_keys_backfill_including_trashed_cases():
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate([("cases", "0012_membership")])
    try:
        case = Proceeding.objects.create(code="SYNTH", is_synthetic=True)
        trashed = Proceeding.all_objects.create(code="OLD", is_synthetic=True, trashed_at=timezone.now())
        version, records = existing_records(case)
        before = record_values(records)
        case_uuid = uuid_for(case)
        assert case_uuid
        wire = encode_row(case, UuidCache())
        assert wire["storage_key"] == str(case.storage_key)
        assert not Matter.objects.filter(pk__in=[case.storage_key, trashed.storage_key]).exists()
    finally:
        MigrationExecutor(connection).migrate(latest)

    assert set(Matter.objects.filter(pk__in=[case.storage_key, trashed.storage_key])
               .values_list("pk", flat=True)) == {case.storage_key, trashed.storage_key}
    assert record_values(records) == before
    assert uuid_for(case) == case_uuid
    assert encode_row(case, UuidCache()) == wire
    assert vault.verify(scope.require_version(case, version).blob)


@pytest.mark.django_db(transaction=True)
def test_legacy_bulk_writes_keep_workspace_identity_consistent():
    # A bulk insert from old code has no ORM reference to Matter and emits no save signals.
    case = Proceeding(code="BULK", storage_key=uuid4())
    ignored = Proceeding(code="BULK", storage_key=uuid4())
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        Proceeding.objects.bulk_create([case])
        Proceeding.objects.bulk_create([ignored], ignore_conflicts=True)
    assert Matter.objects.filter(pk=case.storage_key).exists()
    assert not Matter.objects.filter(pk=ignored.storage_key).exists()
    with pytest.raises(IntegrityError), transaction.atomic():
        Matter.objects.filter(pk=case.storage_key).delete()

    # Offline peers may supply the key on an update. Keep it as the UUID on the wire.
    new_key = uuid4()
    Proceeding.objects.filter(pk=case.pk).update(storage_key=new_key)
    assert not Matter.objects.filter(pk=case.storage_key).exists()
    assert Matter.objects.filter(pk=new_key).exists()
    Proceeding.objects.filter(pk=case.pk).delete()
    assert not Matter.objects.filter(pk=new_key).exists()
