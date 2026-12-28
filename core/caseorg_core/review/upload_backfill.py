"""Older files into uploads: files imported before uploads were recorded get one upload per case, person and day.

A file's upload is the ``ImportBatch`` on the ``InboxEntry`` of its acquisition (``acquisition.inbox_entry.batch``).
Files imported before the Evidence › Files upload tabs have no batch there. ``backfill()`` groups those inbox entries
by case, the person who imported them and the calendar day of the acquisition in the app's time zone
(``settings.TIME_ZONE``, the zone screens show times in), and links each group to one new batch marked
``source_detail = "Grouped by import date"``. It only links inbox entries and adds batches: the vault, items,
versions and acquisitions are never touched. Entries without an inbox entry (copies made from court documents) and
entries that already have a batch are left alone. Running it again adds nothing.

Sync: the desktop and the server may both run it for the same files. Each group's batch is the same row on every
copy: ``request_id`` is ``"backfill:"`` plus a hash of (the case's sync uuid, the importer's username, the day), and
its sync uuid is derived from that ``request_id``. A pulled batch therefore updates the local one, and
``registry.NATURAL_KEYS`` adopts a twin by ``request_id`` should the uuids ever differ. On the server, a pushed copy
that differs only in what was derived (counts, the first file's time) is no conflict (``reconcile``).

Works with the live models or a migration's historical ones (``models_from``).
"""

from __future__ import annotations

import hashlib
import uuid as uuid_mod
from collections import defaultdict
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connections

GROUPED = "Grouped by import date"
PREFIX = "backfill:"
NAMESPACE = uuid_mod.UUID("5c0e1a52-7f0b-4b38-9a43-0f3d6a1e7b21")  # sync uuids of grouped uploads
KINDS = {"email": "email", "mailbox": "email", "chat": "chat"}
# Every table the review 0008 migration (``backfill``) writes: its two tables, and the sync identities and outbox rows
# of those two tables only. The upgrade-recovery tests accept these changes after a completed upgrade and no others.
MIGRATION_WRITES = ("review_importbatch", "review_inboxentry", "sync_identity", "sync_syncchange")


def models_from(apps=None) -> dict:
    if apps is None:
        from django.apps import apps
    return {name: apps.get_model(app, name) for app, name in (
        ("review", "ImportBatch"), ("review", "InboxEntry"), ("documents", "UseGrant"),
        ("documents", "DocumentVersion"), ("cases", "Proceeding"))}


def request_id(proceeding_uuid: str, username: str, day) -> str:
    digest = hashlib.sha256(f"{proceeding_uuid}|{username}|{day.isoformat()}".encode()).hexdigest()[:40]
    return PREFIX + digest


def sync_uuid(key: str) -> uuid_mod.UUID:
    return uuid_mod.uuid5(NAMESPACE, key)


# --------------------------------------------------------------------------- sync identities


def _sync_uuids(cursor, table: str, pks) -> dict:
    pks = [str(pk) for pk in pks]
    if not pks:
        return {}
    cursor.execute("SELECT row_pk, uuid FROM sync_identity WHERE table_name = %s AND row_pk = ANY(%s) "
                   "AND deleted_at IS NULL", [table, pks])
    return {row_pk: str(value) for row_pk, value in cursor.fetchall()}


def _insert_with_uuid(cursor, model, value: uuid_mod.UUID, fields: dict):
    """Insert one batch under ``value``, as the sync applier does (``caseorg.sync_uuid``)."""
    # A uuid is never reused while its tombstone is kept; the batch came back after an unlink (migrating backwards).
    cursor.execute("DELETE FROM sync_identity WHERE table_name = %s AND uuid = %s AND deleted_at IS NOT NULL",
                   [model._meta.db_table, str(value)])
    cursor.execute("SELECT set_config('caseorg.sync_uuid', %s, true)", [str(value)])
    try:
        return model.objects.create(**fields)
    finally:
        cursor.execute("SELECT set_config('caseorg.sync_uuid', '', true)")


# --------------------------------------------------------------------------- grouping


def _case_of(m, acquisition_ids) -> dict:
    """{acquisition id: proceeding id}: the earliest approved grant (the same choice on every copy)."""
    found: dict = {}
    grants = (m["UseGrant"].objects.filter(acquisition_id__in=acquisition_ids, status="approved")
              .order_by("acquisition_id", "reviewed_at", "proceeding__code", "proceeding_id")
              .values_list("acquisition_id", "proceeding_id"))
    for acquisition_id, proceeding_id in grants:
        found.setdefault(acquisition_id, proceeding_id)
    return found


def _kinds(m, entries) -> dict:
    """{acquisition id: version kind} of the version holding the acquisition's bytes."""
    pairs = {(e.acquisition.evidence_item_id, e.acquisition.blob_id) for e in entries if e.acquisition.blob_id}
    if not pairs:
        return {}
    kinds = {}
    versions = m["DocumentVersion"].objects.filter(
        evidence_item_id__in={i for i, _ in pairs}, blob_id__in={b for _, b in pairs}
    ).values_list("evidence_item_id", "blob_id", "kind")
    for item_id, blob_id, kind in versions:
        kinds.setdefault((item_id, blob_id), kind)
    return {e.acquisition_id: kinds.get((e.acquisition.evidence_item_id, e.acquisition.blob_id))
            for e in entries if e.acquisition.blob_id}


def source_type(kinds: list) -> str:
    """Email or chat when every file is one; upload when every one is a file; otherwise other."""
    if kinds and all(k is not None for k in kinds):
        types = {KINDS.get(k, "upload") for k in kinds}
        return types.pop() if len(types) == 1 else "upload"
    return "other"


def groups(m, using="default") -> dict:
    """{(proceeding id, user id, day): {"key", "uuid", "entries": [...]}} for entries without an upload."""
    zone = ZoneInfo(settings.TIME_ZONE)
    entries = list(m["InboxEntry"].objects.using(using).filter(batch__isnull=True)
                   .select_related("acquisition", "acquisition__created_by", "acquisition__evidence_item"))
    if not entries:
        return {}
    cases = _case_of(m, [e.acquisition_id for e in entries])
    with connections[using].cursor() as cursor:
        uuids = _sync_uuids(cursor, m["Proceeding"]._meta.db_table, set(cases.values()))
    codes = dict(m["Proceeding"].objects.filter(pk__in=set(cases.values())).values_list("pk", "code"))
    out: dict = {}
    for entry in entries:
        acquisition = entry.acquisition
        proceeding_id = cases.get(entry.acquisition_id)
        case_id = "" if proceeding_id is None else uuids.get(str(proceeding_id)) or f"code:{codes[proceeding_id]}"
        day = acquisition.created_at.astimezone(zone).date()
        group = (proceeding_id, acquisition.created_by_id, day)
        if group not in out:
            key = request_id(case_id, acquisition.created_by.username, day)
            out[group] = {"key": key, "uuid": sync_uuid(key), "entries": []}
        out[group]["entries"].append(entry)
    return out


# --------------------------------------------------------------------------- forwards and backwards


def backfill(apps=None, using="default") -> int:
    """Link every file without an upload to its day's grouped upload. Returns how many files were linked."""
    m = models_from(apps)
    Batch, Entry = m["ImportBatch"], m["InboxEntry"]
    found = groups(m, using)
    linked = 0
    with connections[using].cursor() as cursor:
        for (proceeding_id, user_id, _day), group in sorted(found.items(), key=lambda kv: kv[1]["key"]):
            entries = group["entries"]
            kinds = _kinds(m, entries)
            first = min(e.acquisition.created_at for e in entries)
            batch = Batch.objects.using(using).filter(request_id=group["key"]).first()
            if batch is None:
                batch = _insert_with_uuid(cursor, Batch, group["uuid"], {
                    "request_id": group["key"], "source_type": source_type([kinds.get(e.acquisition_id)
                                                                            for e in entries]),
                    "source_detail": GROUPED, "status": "complete", "scope_suggestion_id": proceeding_id,
                    "initiated_by_id": user_id,
                    "is_synthetic": all(e.acquisition.evidence_item.is_synthetic for e in entries),
                })
                Batch.objects.using(using).filter(pk=batch.pk).update(created_at=first)
            linked += Entry.objects.using(using).filter(pk__in=[e.pk for e in entries], batch__isnull=True).update(
                batch=batch)
            total = Entry.objects.using(using).filter(batch=batch).count()
            counts = {"files": total, "imported": total, "duplicates": 0, "failed": 0}
            if batch.counts != counts:
                Batch.objects.using(using).filter(pk=batch.pk).update(counts=counts)
    return linked


def unlink(apps=None, using="default") -> int:
    """Undo: unlink files from grouped uploads and delete those uploads only. Returns how many were deleted."""
    m = models_from(apps)
    grouped = m["ImportBatch"].objects.using(using).filter(source_detail=GROUPED, request_id__startswith=PREFIX)
    m["InboxEntry"].objects.using(using).filter(batch__in=grouped).update(batch=None)
    return grouped.delete()[0]


def reconcile(current: dict, values: dict, changed: list, *, matched: bool = False):
    """Push check (``hooks.register_reconciler``): two copies grouping the same files is not a competing edit.

    The batch is the same on both (same ``request_id``); what differs was derived from the files each copy held, and
    the server's row stays. The desktop receives it on its next pull."""
    key = current.get("request_id") or ""
    if key.startswith(PREFIX) and values.get("request_id", key) == key:
        return [], False
    return changed, False
