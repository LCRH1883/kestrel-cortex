"""Older files into uploads: one upload per case, person and import day, safe to run on the desktop and the server.

Synthetic data only. The two-sided sync tests use one database as in ``sync/test_sync_saved_views.py``: the hub's
push endpoint for the server side, ``applier.apply_batch`` for the desktop's receiving side.
"""

import datetime
import importlib
import types
import uuid

import pytest
import io

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import Acquisition, DocumentVersion
from caseorg_core.review import services, upload_backfill
from caseorg_core.review.models import ImportBatch, InboxEntry, PrivilegeAssessment
from caseorg_core.sync import applier, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncChange, SyncConflict
from caseorg_core.sync.s3_testing import HubTransport

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("vancouver")]

PAGES = [("Synthetic page.", "text")]
UTC = datetime.UTC
BATCH_TABLE = ImportBatch._meta.db_table


@pytest.fixture
def vancouver():
    with override_settings(TIME_ZONE="America/Vancouver"):
        yield


@pytest.fixture
def owner():
    return get_user_model().objects.create_superuser("bf-owner", password="a-long-test-password")


@pytest.fixture
def case_a():
    return Proceeding.objects.create(code="BFA", title="A", is_synthetic=True)


@pytest.fixture
def case_b():
    return Proceeding.objects.create(code="BFB", title="B", is_synthetic=True)


def _file(user, case, label, when, kind=None):
    """An older file: imported at ``when`` with an inbox entry but no upload."""
    item, version, acquisition = make_source(user, case, label, PAGES)
    if kind:
        DocumentVersion.objects.filter(pk=version.pk).update(kind=kind)
    Acquisition.objects.filter(pk=acquisition.pk).update(created_at=when)
    InboxEntry.objects.create(acquisition=acquisition, intake_status=InboxEntry.Status.CLASSIFIED)
    return item


def _batch_of(label):
    return InboxEntry.objects.get(acquisition__evidence_item__label=label).batch


def _grouped():
    return ImportBatch.objects.filter(source_detail=upload_backfill.GROUPED)


# --------------------------------------------------------------------------- grouping


def test_files_are_grouped_by_case_person_and_day_in_the_app_time_zone(owner, case_a, case_b):
    colleague = get_user_model().objects.create_user("bf-colleague", password="pw")
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))  # 1 Mar, 13:00 Vancouver
    _file(owner, case_a, "EV-BF-2", datetime.datetime(2026, 3, 2, 6, tzinfo=UTC))  # still 1 Mar, 23:00 Vancouver
    _file(owner, case_a, "EV-BF-3", datetime.datetime(2026, 3, 2, 9, tzinfo=UTC))  # 2 Mar
    _file(colleague, case_a, "EV-BF-4", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    _file(owner, case_b, "EV-BF-5", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))

    assert upload_backfill.backfill() == 5

    first = _batch_of("EV-BF-1")
    assert _batch_of("EV-BF-2") == first
    assert len({first, _batch_of("EV-BF-3"), _batch_of("EV-BF-4"), _batch_of("EV-BF-5")}) == 4
    assert _grouped().count() == 4
    assert first.source_type == ImportBatch.SourceType.UPLOAD
    assert first.status == ImportBatch.Status.COMPLETE
    assert first.counts == {"files": 2, "imported": 2, "duplicates": 0, "failed": 0}
    assert first.initiated_by == owner and first.scope_suggestion == case_a and first.is_synthetic
    assert first.request_id.startswith("backfill:")
    assert first.created_at == datetime.datetime(2026, 3, 1, 20, tzinfo=UTC)  # the day's first file: "Upload 1 Mar"
    assert uuid_for(first) == upload_backfill.sync_uuid(first.request_id)


def test_the_type_is_kept_when_it_can_be_told(owner, case_a):
    when = datetime.datetime(2026, 3, 1, 20, tzinfo=UTC)
    _file(owner, case_a, "EV-BF-1", when, kind=DocumentVersion.Kind.EMAIL)
    _file(owner, case_a, "EV-BF-2", when, kind=DocumentVersion.Kind.MAILBOX)
    upload_backfill.backfill()
    assert _batch_of("EV-BF-1").source_type == ImportBatch.SourceType.EMAIL
    assert upload_backfill.source_type(["chat", "chat"]) == "chat"
    assert upload_backfill.source_type(["pdf", "email"]) == "upload"
    assert upload_backfill.source_type(["pdf", None]) == "other"  # a physical item with no file


def test_running_it_twice_adds_nothing(owner, case_a):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload_backfill.backfill()
    batches, changes = ImportBatch.objects.count(), SyncChange.objects.count()
    assert upload_backfill.backfill() == 0
    assert ImportBatch.objects.count() == batches and SyncChange.objects.count() == changes


def test_files_that_already_have_an_upload_are_left_alone(owner, case_a):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload = ImportBatch.objects.create(request_id="drawer-1", initiated_by=owner)
    InboxEntry.objects.filter(acquisition__evidence_item__label="EV-BF-1").update(batch=upload)
    assert upload_backfill.backfill() == 0
    assert not _grouped().exists()


def test_a_new_file_later_on_the_same_day_joins_its_group(owner, case_a):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload_backfill.backfill()
    _file(owner, case_a, "EV-BF-2", datetime.datetime(2026, 3, 1, 21, tzinfo=UTC))
    assert upload_backfill.backfill() == 1
    batch = _batch_of("EV-BF-1")
    assert _batch_of("EV-BF-2") == batch and batch.counts["files"] == 2 and _grouped().count() == 1


# --------------------------------------------------------------------------- tabs and counts


def test_the_tab_counts_include_grouped_uploads_without_leaks(owner, case_a, case_b):
    client = APIClient()
    client.force_authenticate(owner)
    when = datetime.datetime(2026, 3, 1, 20, tzinfo=UTC)
    _file(owner, case_a, "EV-BF-1", when)
    privileged = _file(owner, case_a, "EV-BF-2", when)
    _file(owner, case_b, "EV-BF-3", when)  # the same day and person, another case
    services.record_assessment(item=privileged, user=owner, state=PrivilegeAssessment.State.ASSERTED,
                               proceeding=case_a)
    upload_backfill.backfill()
    mine, theirs = _batch_of("EV-BF-1"), _batch_of("EV-BF-3")
    assert mine != theirs and mine.counts["files"] == 2 and theirs.counts["files"] == 1

    def uploads(view):
        res = client.get(f"/api/proceedings/BFA/evidence-view-counts?view={view}")
        assert res.status_code == 200, res.content
        return [(u["id"], u["count"], u["source_type"]) for u in res.json()["uploads"]]

    assert uploads("court") == [(mine.id, 1, "upload")]
    assert uploads("privileged") == [(mine.id, 1, "upload")]
    assert uploads("all") == [(mine.id, 2, "upload")]
    labels = [r["label"] for r in client.get(f"/api/proceedings/BFA/evidence?upload={mine.id}&view=all").json()]
    assert labels == ["EV-BF-1", "EV-BF-2"]
    assert client.get(f"/api/proceedings/BFA/evidence?upload={theirs.id}&view=all").json() == []


def test_an_upload_with_no_visible_files_is_left_out_of_the_tabs(owner, case_a):
    """An empty batch (two copies that grouped the same file differently, one link won) never shows."""
    client = APIClient()
    client.force_authenticate(owner)
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload_backfill.backfill()
    empty = ImportBatch.objects.create(request_id="backfill:other-copy", initiated_by=owner,
                                       scope_suggestion=case_a, source_detail=upload_backfill.GROUPED)
    for view in ("court", "privileged", "all"):
        uploads = client.get(f"/api/proceedings/BFA/evidence-view-counts?view={view}").json()["uploads"]
        assert empty.id not in [u["id"] for u in uploads]
        assert all(u["count"] > 0 for u in uploads)


# --------------------------------------------------------------------------- the command


def test_the_command_links_files_that_arrived_later_and_is_safe_to_run_again(owner, case_a):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload_backfill.backfill()  # the upgrade's run
    _file(owner, case_a, "EV-BF-2", datetime.datetime(2026, 3, 1, 21, tzinfo=UTC))  # synced in afterwards
    out = io.StringIO()
    call_command("backfill_upload_batches", stdout=out)
    assert "Linked 1 file " in out.getvalue()
    assert _batch_of("EV-BF-2") == _batch_of("EV-BF-1") and _grouped().count() == 1
    batches, changes = ImportBatch.objects.count(), SyncChange.objects.count()
    out = io.StringIO()
    call_command("backfill_upload_batches", stdout=out)
    assert "Linked 0 files " in out.getvalue()
    assert ImportBatch.objects.count() == batches and SyncChange.objects.count() == changes


# --------------------------------------------------------------------------- both sides backfill, then sync


def _change(obj, **fields) -> dict:
    model = type(obj)
    out = {"seq": 1, "op": "U", "table": model._meta.db_table, "model": model._meta.label,
           "uuid": str(uuid_for(obj)), "fields": {**rows.encode_row(obj, rows.UuidCache()), **fields}}
    if key := rows.natural_key(obj, rows.UuidCache()):
        out["natural_key"] = key
    return out


def _other_copy(batch) -> dict:
    """The same group as the other copy made it: it held another file, so its counts and first time differ."""
    return _change(batch, counts={"files": 3, "imported": 3, "duplicates": 0, "failed": 0},
                   created_at="2026-03-01T18:00:00+00:00")


def test_the_desktop_pulls_the_servers_grouped_upload_without_a_clash(owner, case_a):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload_backfill.backfill()  # the desktop's own run
    batch = _batch_of("EV-BF-1")
    summary = applier.apply_batch([_other_copy(batch)], default_user=owner)  # the server's run arrives
    assert summary["errors"] == [] and summary["integrity_alarms"] == [] and summary["applied"] == 1, summary
    assert _grouped().count() == 1 and _batch_of("EV-BF-1") == batch
    batch.refresh_from_db()
    assert batch.counts["files"] == 3  # the server's row wins on the desktop


def test_a_pulled_twin_under_another_sync_id_is_adopted_by_its_request_id(owner, case_a):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload_backfill.backfill()
    batch = _batch_of("EV-BF-1")
    twin = {**_other_copy(batch), "uuid": str(uuid.uuid4())}
    summary = applier.apply_batch([twin], default_user=owner)
    assert summary["errors"] == [] and summary["applied"] == 1, summary
    assert _grouped().count() == 1 and str(uuid_for(_batch_of("EV-BF-1"))) == twin["uuid"]


@pytest.fixture
def token(owner):
    api = APIClient()
    api.force_authenticate(owner)
    code = api.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json").json()["code"]
    status, body = HubTransport().request_json("POST", "https://hub.example/api/sync/v1/pair", body={
        "pairing_code": code, "replica_uuid": str(uuid.uuid4()), "device_name": "Laptop"})
    assert status == 201, body
    return body["device_token"]


def _push(token, changes, cursor):
    status, body = HubTransport().request_json("POST", "https://hub.example/api/sync/v1/push", token=token,
                                               body={"last_pulled_cursor": cursor, "changes": changes})
    assert status == 200, body
    return body


def test_the_server_takes_the_desktops_grouped_upload_without_a_conflict(owner, case_a, token):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    cursor = serializer.latest_cursor()  # the desktop's last pull came before the server's run
    upload_backfill.backfill()  # the server's own run
    batch = _batch_of("EV-BF-1")
    entry = InboxEntry.objects.get(batch=batch)
    body = _push(token, [_other_copy(batch), _change(entry)], cursor)  # the desktop's run arrives
    assert body["conflicts"] == [] and body["errors"] == [] and body["integrity_alarms"] == [], body
    assert not SyncConflict.objects.exists()
    batch.refresh_from_db()
    assert _grouped().count() == 1 and _batch_of("EV-BF-1") == batch
    assert batch.counts["files"] == 1  # the server's row stays; the desktop receives it on its next pull


def test_a_desktop_upload_new_to_the_server_is_kept_and_reused_by_its_own_run(owner, case_a, token):
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    cursor = serializer.latest_cursor()
    upload_backfill.backfill()  # stands in for the desktop's run; then the server never had it
    batch = _batch_of("EV-BF-1")
    change, sync_id = _change(batch), uuid_for(batch)
    upload_backfill.unlink()
    with connection.cursor() as cur:
        cur.execute("DELETE FROM sync_identity WHERE uuid = %s", [str(sync_id)])
    body = _push(token, [change], cursor)
    assert body["errors"] == [] and body["conflicts"] == [], body
    assert upload_backfill.backfill() == 1  # the server's run later links to the pushed upload
    linked = _batch_of("EV-BF-1")
    assert uuid_for(linked) == sync_id and _grouped().count() == 1


def test_another_upload_with_a_different_request_id_still_conflicts_as_before():
    current = {"request_id": "drawer-1", "counts": {}}
    assert upload_backfill.reconcile(current, {"request_id": "drawer-1"}, ["counts"]) == (["counts"], False)
    grouped = {"request_id": "backfill:abc", "counts": {}}
    assert upload_backfill.reconcile(grouped, {"request_id": "backfill:abc"}, ["counts"]) == ([], False)


# --------------------------------------------------------------------------- migrating backwards


def test_migrating_backwards_unlinks_and_deletes_only_grouped_uploads(owner, case_a):
    migration = importlib.import_module("caseorg_core.review.migrations.0008_backfill_upload_batches")
    editor = types.SimpleNamespace(connection=connection)
    _file(owner, case_a, "EV-BF-1", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    _file(owner, case_a, "EV-BF-2", datetime.datetime(2026, 3, 1, 20, tzinfo=UTC))
    upload = ImportBatch.objects.create(request_id="drawer-1", initiated_by=owner)
    InboxEntry.objects.filter(acquisition__evidence_item__label="EV-BF-2").update(batch=upload)
    migration.forwards(django_apps, editor)
    assert _batch_of("EV-BF-1").source_detail == upload_backfill.GROUPED
    migration.backwards(django_apps, editor)
    assert _batch_of("EV-BF-1") is None and not _grouped().exists()
    assert _batch_of("EV-BF-2") == upload  # a real upload is kept
    migration.forwards(django_apps, editor)  # and forwards again reuses the same sync id
    assert uuid_for(_batch_of("EV-BF-1")) == upload_backfill.sync_uuid(_batch_of("EV-BF-1").request_id)
