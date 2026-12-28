"""Filing an Inbox item in a case on one copy reaches the other one, files and all, without a sync alarm."""

from __future__ import annotations

import importlib
import io
import uuid
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures, numbering, scope, vault
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import CaseEvidence, EvidenceItem, UseGrant
from caseorg_core.review import move, services

from . import applier, client, labels
from .identity import uuid_for
from .models import LabelBlock, SyncCasePolicy, SyncConflict, SyncPairingCode, SyncPeer
from .s5_testing import HUB_URL, Copies, CopyTransport

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def pair(transactional_db):
    copies = Copies(f"fl{uuid.uuid4().hex[:6]}")
    try:
        hub, desk = copies.create("hub"), copies.create("desk")
        for copy in (hub, desk):
            with copies.on(copy):
                copy.user = get_user_model().objects.create_superuser("filing-owner", password="a-long-test-password")
        with copies.on(hub):
            case = Proceeding.objects.create(code="FL", court_file_number="F-FL", court="Test court", title="FL")
            case_uuid = uuid_for(case)
            SyncCasePolicy.objects.create(proceeding_uuid=case_uuid, allow_privileged_sync=True)
            import_file(user=hub.user, stream=io.BytesIO(fixtures.text_pdf([["To be filed"]])), filename="a.pdf",
                        proceeding=None, request_id=uuid.uuid4().hex, synthetic=True)
            _, code = SyncPairingCode.issue(hub.user, "desk")
        transport = CopyTransport(copies, hub)
        with copies.on(desk):
            client.pair_with_hub(HUB_URL, code, "Desk", desk.user, transport=transport)
            SyncCasePolicy.objects.create(proceeding_uuid=case_uuid, allow_privileged_sync=True)

        def sync():
            with copies.on(desk):
                out = client.sync_once(user=desk.user, transport=transport)
                assert out["status"] == SyncPeer.Status.SYNCED, out
                return out

        yield copies, hub, desk, sync
    finally:
        copies.drop()


def _file(copy):
    case = Proceeding.objects.get(code="FL")
    acq = EvidenceItem.objects.get().acquisitions.get()
    services.assign([acq], case, purpose="litigation", audience="private", user=copy.user)


def _filed(copies, copy):
    with copies.on(copy):
        item = EvidenceItem.objects.get()
        case = Proceeding.objects.get(code="FL")
        version, acq = item.versions.get(), item.acquisitions.get()
        return {
            "owner": item.proceeding_id == case.pk,
            "stored": version.blob.proceeding_id == case.pk and version.blob_id == acq.blob_id,
            "readable": vault.verify(version.blob),
            "visible": scope.visible_versions(case, item).exists(),
        }


FILED = {"owner": True, "stored": True, "readable": True, "visible": True}


@pytest.mark.parametrize("where", ["hub", "desk"])
def test_an_item_filed_on_one_copy_is_filed_on_the_other(pair, monkeypatch, where):
    copies, hub, desk, sync = pair
    alarms = []

    class Watched(applier.Alarm):
        def __init__(self, fields):
            super().__init__(fields)
            alarms.append(fields)

    monkeypatch.setattr(applier, "Alarm", Watched)
    sync()
    here = hub if where == "hub" else desk
    with copies.on(desk):
        assert EvidenceItem.objects.get().proceeding_id is None
    with copies.on(here):
        _file(here)
    for _ in range(3):
        sync()
    assert alarms == []
    assert _filed(copies, hub) == FILED
    assert _filed(copies, desk) == FILED


def test_the_vault_migration_refuses_on_a_paired_copy(pair):
    copies, hub, desk, _sync = pair
    for copy in (hub, desk):
        with copies.on(copy):
            with pytest.raises(CommandError, match="syncs with another"):
                call_command("migrate_case_vaults")
            call_command("migrate_case_vaults", "--dry-run", stdout=io.StringIO())


def test_the_case_key_is_made_from_what_paired_copies_share(pair):
    copies, hub, _desk, _sync = pair
    migration = importlib.import_module("caseorg_core.cases.migrations.0011_proceeding_storage_key")
    with copies.on(hub):
        case = Proceeding.objects.get(code="FL")
        assert migration._sync_uuids(connection)[str(case.pk)] == uuid_for(case)


def test_paired_copies_give_an_older_shared_item_the_same_owner(pair):
    copies, hub, desk, sync = pair
    migration = importlib.import_module("caseorg_core.documents.migrations.0025_case_owned_evidence_and_vaults")
    with copies.on(hub):
        _file(hub)
        other = Proceeding.objects.create(code="FM", court_file_number="F-FM", court="Test court", title="FM")
        SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(other), allow_privileged_sync=True)
        item = EvidenceItem.objects.get()
        UseGrant.objects.create(acquisition=item.acquisitions.get(), proceeding=other, status=UseGrant.Status.APPROVED)
        CaseEvidence.objects.create(proceeding=other, evidence_item=item)
        CaseEvidence.objects.update(added_at=timezone.now())
        EvidenceItem.objects.update(proceeding=None)
        other_uuid = uuid_for(other)
    with copies.on(desk):
        SyncCasePolicy.objects.create(proceeding_uuid=other_uuid, allow_privileged_sync=True)
    for _ in range(2):
        sync()
    owners = []
    for copy in (hub, desk):
        with copies.on(copy):
            EvidenceItem.objects.update(proceeding=None)
            assert CaseEvidence.objects.count() == 2
            migration._backfill_single_case_ownership(apps, SimpleNamespace(connection=connection))
            owners.append(uuid_for(EvidenceItem.objects.get().proceeding))
    assert owners[0] == owners[1]
    for _ in range(2):
        sync()
    for copy in (hub, desk):
        with copies.on(copy):
            assert not SyncConflict.objects.exists()
            assert uuid_for(EvidenceItem.objects.get().proceeding) == owners[0]


def test_a_tie_for_owner_does_not_depend_on_local_row_numbers():
    pick = importlib.import_module("caseorg_core.documents.migrations.0025_case_owned_evidence_and_vaults")._first_case
    assert pick([(1, 7), (1, 8)], {"7": "bb", "8": "aa"}) == 8
    assert pick([(1, 3), (1, 4)], {"3": "aa", "4": "bb"}) == 3
    assert pick([(2, 3), (1, 4)], {"3": "aa", "4": "bb"}) == 4 and pick([], {}) is None


def test_a_cases_numbers_keep_clear_of_the_ones_a_desktop_holds(db):
    case = Proceeding.objects.create(code="NB", court_file_number="F-NB", court="Test court", title="NB")
    assert numbering.next_label(proceeding=case) == "EV-0001"
    # A desktop numbers its cases' files from the series every case shares, possibly offline.
    LabelBlock.objects.create(series=labels.EVIDENCE, start=2, end=9, next_value=2, replica=uuid.uuid4())
    assert numbering.next_label(proceeding=case) == "EV-0010"


@pytest.mark.parametrize("refiled", ["hub", "desk"])
def test_an_item_taken_out_of_its_case_and_filed_in_another_is_there_on_both_copies(pair, monkeypatch, refiled):
    """Filed on the desktop, taken out there, filed in another case on either copy: one item, same case, no alarm."""
    copies, hub, desk, sync = pair
    alarms = []
    real = applier.Alarm.__init__
    monkeypatch.setattr(applier.Alarm, "__init__", lambda self, fields: (alarms.append(fields), real(self, fields))[1])
    with copies.on(hub):
        other = Proceeding.objects.create(code="FM", court_file_number="F-FM", court="Test court", title="FM")
        other_uuid = uuid_for(other)
        SyncCasePolicy.objects.create(proceeding_uuid=other_uuid, allow_privileged_sync=True)
    with copies.on(desk):
        SyncCasePolicy.objects.create(proceeding_uuid=other_uuid, allow_privileged_sync=True)
    sync()
    with copies.on(desk):
        _file(desk)
    sync()
    with copies.on(desk):
        item = EvidenceItem.objects.get()
        out = move.move_item(Proceeding.objects.get(code="FL"), item, to="inbox", reason="Wrong case", user=desk.user)
        assert out["released"] is True
    sync()
    where = hub if refiled == "hub" else desk
    with copies.on(where):
        services.assign([EvidenceItem.objects.get().acquisitions.get()], Proceeding.objects.get(code="FM"),
                        purpose="litigation", audience="private", user=where.user)
    for _ in range(3):
        sync()
    assert alarms == []
    for copy in (hub, desk):
        with copies.on(copy):
            assert not SyncConflict.objects.exists()
            item, fl, fm = EvidenceItem.objects.get(), *(Proceeding.objects.get(code=c) for c in ("FL", "FM"))
            version = item.versions.get()
            assert item.proceeding_id == fm.pk and version.blob.proceeding_id == fm.pk
            assert item.acquisitions.get().blob_id == version.blob_id and vault.verify(version.blob)
            assert scope.visible_items(fm).filter(pk=item.pk).exists()
            assert not scope.visible_items(fl).filter(pk=item.pk).exists()
            assert not CaseEvidence.objects.filter(proceeding=fl).exists()


@pytest.mark.parametrize("where", ["hub", "desk"])
def test_an_item_filed_back_in_the_same_case_is_never_lost_to_another(pair, where):
    """Sync never loosens a withdrawn permission, so the item does not come back into the case on the other copy by
    itself. That copy knows it was filed again: it will not hand it to a third case, and filing it there settles it."""
    copies, hub, desk, sync = pair
    here, there = (hub, desk) if where == "hub" else (desk, hub)
    sync()
    with copies.on(here):
        Proceeding.objects.create(code="FM", court_file_number="F-FM", court="Test court", title="FM")
        _file(here)
    sync()
    with copies.on(here):
        move.move_item(Proceeding.objects.get(code="FL"), EvidenceItem.objects.get(), to="inbox", reason="Oops",
                       user=here.user)
    sync()
    with copies.on(here):
        _file(here)
    for _ in range(3):
        sync()
    assert _filed(copies, here) == FILED
    assert _filed(copies, there) == {**FILED, "visible": False}
    with copies.on(there):
        with pytest.raises(ValidationError, match="filed in FL again on another computer"):
            services.assign([EvidenceItem.objects.get().acquisitions.get()], Proceeding.objects.get(code="FM"),
                            purpose="litigation", audience="private", user=there.user)
        _file(there)
    for _ in range(2):
        sync()
    assert _filed(copies, hub) == FILED
    assert _filed(copies, desk) == FILED
