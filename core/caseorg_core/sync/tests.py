"""Sync S0: model classification, identity map triggers, UUIDv7, label counters and blocks."""

import threading
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection

from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.documents import intake
from caseorg_core.sync import labels, registry
from caseorg_core.sync.identity import check_identity, current_replica, install_identity, object_for, uuid_for, uuids_for
from caseorg_core.sync.models import LabelBlock, Replica, SyncIdentity


def _proceeding(code="S0"):
    return Proceeding.objects.create(code=code, court_file_number="S-0", court="Test court", title="Sync test")


def _identity(obj):
    return SyncIdentity.objects.filter(table_name=obj._meta.db_table, row_pk=str(obj.pk))


# --------------------------------------------------------------------------- registry


def test_every_model_is_classified():
    missing = registry.unclassified()
    assert not missing, (
        "These models have no sync class. Add each to REGISTRY in server/sync/registry.py "
        f"(immutable / mutable / safety / derived_kept / rebuilt / local): {', '.join(missing)}"
    )


def test_registry_uses_known_classes_only():
    assert set(registry.REGISTRY.values()) <= set(registry.CLASSES)


def test_safety_and_append_only_log_classifications():
    assert registry.REGISTRY["chats.ChatPrivilegeMark"] == registry.SAFETY
    assert registry.REGISTRY["chats.ChatPrivilegeMarkLog"] == registry.IMMUTABLE
    assert registry.REGISTRY["review.Restriction"] == registry.SAFETY
    assert registry.REGISTRY["review.RestrictionChange"] == registry.IMMUTABLE
    assert registry.REGISTRY["documents.UseGrant"] == registry.SAFETY
    assert registry.REGISTRY["documents.UseGrantChange"] == registry.IMMUTABLE


def test_local_and_rebuilt_tables_get_no_triggers(db):
    covered = {m._meta.db_table for m in registry.identity_models()}
    assert "cases_proceeding" in covered and "documents_blob" in covered
    assert "correspondence_mailaccount" not in covered  # local: secrets
    assert "ai_passageembedding" not in covered  # rebuilt
    assert "search_chunkembedding" not in covered  # rebuilt
    assert "sync_identity" not in covered


def test_every_per_machine_field_is_declared():
    missing = registry.undeclared_local_fields()
    assert not missing, (
        "These fields of synced models point at a model that belongs to one installation only. A sync must neither "
        "send nor overwrite them: add each to LOCAL_FIELDS in sync/registry.py (and make it nullable), or classify "
        f"the model it points at as synced: {', '.join(missing)}"
    )


def test_declared_per_machine_fields_exist_are_nullable_and_point_at_local_models():
    from django.apps import apps

    found = registry.local_references()
    for label, names in registry.LOCAL_FIELDS.items():
        model = apps.get_model(label)
        assert registry.classify(model) in registry.IDENTITY_CLASSES, f"{label} is not synced: nothing to declare"
        for name in names:
            field = model._meta.get_field(name)
            assert name in found.get(label, set()), f"{label}.{name} does not point at a local model"
            assert field.null, f"{label}.{name} must be nullable: a row from another machine arrives without it"
            assert registry.is_local_field(model, name)
    assert not registry.is_local_field(apps.get_model("documents.Blob"), "sha256")


def test_an_undeclared_per_machine_field_is_caught():
    from caseorg_core.documents.models import Blob, StorageVolume

    # The real case, as if nobody had declared it.
    assert "documents.Blob.volume" in registry.undeclared_local_fields(declared={})
    assert "documents.Blob.volume" not in registry.undeclared_local_fields()
    # Only for synced models, and never for a reference to a user (mapped between replicas, not per machine).
    assert registry.undeclared_local_fields(models=[StorageVolume], declared={}) == []
    assert not any(name.endswith((".created_by", ".user")) for name in registry.undeclared_local_fields(declared={}))
    assert registry.undeclared_local_fields(models=[Blob], declared={}) == ["documents.Blob.volume"]


# --------------------------------------------------------------------------- identity map


@pytest.mark.django_db
def test_orm_insert_gets_a_v7_identity():
    p = _proceeding()
    ident = _identity(p).get()
    assert ident.uuid.version == 7
    assert ident.deleted_at is None
    assert ident.origin_replica == current_replica().uuid
    assert uuid_for(p) == ident.uuid
    assert object_for(Proceeding, ident.uuid) == p


@pytest.mark.django_db
def test_bulk_create_and_raw_sql_get_identities():
    parties = Party.objects.bulk_create([Party(name=f"Bulk {i}", kind="person") for i in range(5)])
    with connection.cursor() as cur:
        cur.execute("INSERT INTO cases_party (name, kind, short_name) VALUES ('Raw', 'person', '') RETURNING id")
        raw_id = cur.fetchone()[0]
    mapping = uuids_for(Party.objects.filter(name__in=[f"Bulk {i}" for i in range(5)] + ["Raw"]))
    assert len(mapping) == 6
    assert raw_id in mapping
    assert len(set(mapping.values())) == 6
    assert {p.pk for p in parties} <= set(mapping)


@pytest.mark.django_db
def test_delete_keeps_a_tombstone_and_a_reused_pk_gets_a_new_identity():
    party = Party.objects.create(name="Gone", kind="person")
    old = uuid_for(party)
    pk = party.pk
    party.delete()
    tomb = SyncIdentity.objects.get(uuid=old)
    assert tomb.deleted_at is not None
    assert uuid_for(Party(pk=pk)) is None
    Party.objects.create(pk=pk, name="Back", kind="person")  # same pk, inserted explicitly
    assert uuid_for(Party(pk=pk)) not in (None, old)
    assert SyncIdentity.objects.filter(table_name="cases_party", row_pk=str(pk)).count() == 2


@pytest.mark.django_db
def test_forced_uuid_is_kept():
    forced = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8057")
    with connection.cursor() as cur:
        cur.execute("SELECT set_config('caseorg.sync_uuid', %s, true)", [str(forced)])
        party = Party.objects.create(name="Incoming", kind="person")
        cur.execute("SELECT set_config('caseorg.sync_uuid', '', true)")
    assert uuid_for(party) == forced
    assert uuid_for(Party.objects.create(name="Local", kind="person")) != forced


@pytest.mark.django_db
def test_uuid_v7_format_and_time_order():
    values = []
    with connection.cursor() as cur:
        for _ in range(3):
            cur.execute("SELECT caseorg_uuid_v7()")
            values.append(cur.fetchone()[0])
            cur.execute("SELECT pg_sleep(0.003)")
    assert all(v.version == 7 and v.variant == uuid.RFC_4122 for v in values)
    assert values == sorted(values)
    assert len(set(values)) == 3


@pytest.mark.django_db
def test_backfill_and_check_cover_rows_inserted_without_triggers():
    party = Party.objects.create(name="Before", kind="person")
    with connection.cursor() as cur:
        cur.execute("ALTER TABLE cases_party DISABLE TRIGGER caseorg_sync_ins")
        cur.execute("INSERT INTO cases_party (name, kind, short_name) VALUES ('Untracked', 'person', '')")
        cur.execute("ALTER TABLE cases_party ENABLE TRIGGER caseorg_sync_ins")
    report = check_identity()
    assert report["missing_rows"].get("cases_party") == 1
    with pytest.raises(CommandError):
        call_command("sync_identity", "--check")
    install_identity(backfill_all=True)
    assert check_identity()["ok"]
    assert uuid_for(party) is not None
    call_command("sync_identity", "--check")


@pytest.mark.django_db
def test_install_adds_triggers_to_a_table_missing_them():
    with connection.cursor() as cur:
        cur.execute("DROP TRIGGER caseorg_sync_ins ON cases_party")
        cur.execute("DROP TRIGGER caseorg_sync_del ON cases_party")
    assert "cases_party" in check_identity()["missing_triggers"]
    report = install_identity()
    assert "cases_party" in report["triggers_added"]
    assert check_identity()["missing_triggers"] == []


# --------------------------------------------------------------------------- labels


@pytest.mark.django_db
def test_evidence_counter_continues_from_the_existing_sequence():
    with connection.cursor() as cur:
        cur.execute("SELECT setval('evidence_label_seq', 41)")  # last used: EV-0041
    assert intake.next_label() == "EV-0042"
    assert intake.next_label() == "EV-0043"
    with connection.cursor() as cur:  # kept in step, so an older version would continue correctly
        cur.execute("SELECT last_value FROM evidence_label_seq")
        assert cur.fetchone()[0] == 43


@pytest.mark.django_db
def test_hub_skips_a_reserved_block_and_spoke_uses_it():
    with connection.cursor() as cur:
        cur.execute("SELECT setval('evidence_label_seq', 9)")
    spoke = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8058")
    assert labels.next_number("evidence") == 10
    block = labels.reserve_block("evidence", 5, spoke)
    assert (block.start, block.end) == (11, 15)
    assert labels.next_number("evidence") == 16  # the hub never hands out 11–15

    Replica.objects.filter(pk=1).update(uuid=spoke, role=Replica.Role.SPOKE)
    got = [labels.next_number("evidence") for _ in range(5)]
    assert got == [11, 12, 13, 14, 15]
    assert LabelBlock.objects.get(pk=block.pk).exhausted_at is not None
    with pytest.raises(labels.NoLabelBlock):
        labels.next_number("evidence")
    with pytest.raises(PermissionError):
        labels.reserve_block("evidence", 5, spoke)


@pytest.mark.django_db
def test_floor_and_analysis_series_continue_from_existing_ids():
    from caseorg_legal.analysis.models import Incident

    p = _proceeding("S1")
    user = get_user_model().objects.create_user("sync-test")
    for n in (1, 2, 7):
        Incident.objects.create(proceeding=p, local_id=f"INC-{n}", label=f"Incident {n}", created_by=user)
    series = labels.analysis_series(p, "INC-")
    assert series == f"analysis:{uuid_for(p)}:INC-"
    assert labels.next_number(series) == 8
    assert labels.next_number(series, floor=20) == 20
    assert labels.next_number(series) == 21
    # reuse (analysis ids): a freed highest number comes back, but never one inside a reserved block
    assert labels.next_number(series, floor=8, reuse=True) == 8
    labels.reserve_block(series, 3, uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8059"))  # 22–24
    assert labels.next_number(series, floor=22, reuse=True) == 25
    assert labels.next_number(series) == 26


@pytest.mark.django_db(transaction=True)
def test_parallel_allocations_never_repeat():
    labels.next_number("parallel-test")  # create the counter first
    results, errors = [], []

    def worker():
        from django.db import connection as conn

        try:
            for _ in range(10):
                results.append(labels.next_number("parallel-test"))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(results) == 40 and len(set(results)) == 40
