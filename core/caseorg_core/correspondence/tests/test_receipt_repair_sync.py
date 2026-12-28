"""A historical repair survives a real sync to a database with different receipt IDs."""

import uuid

from django.contrib.auth import get_user_model
from django.db import connection

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import AttachmentReceiptCorrection
from caseorg_core.correspondence.services import attachment_repair
from caseorg_core.documents.models import Acquisition, FamilyLink
from caseorg_core.sync import client
from caseorg_core.sync.models import SyncPairingCode, SyncPeer
from caseorg_core.sync.s5_testing import Copies, CopyTransport, HUB_URL

from .test_mail import ingest, message


def test_confirmed_correction_reaches_remapped_receipts(transactional_db, settings, tmp_path):
    settings.VAULT_DIR = tmp_path
    copies = Copies(f"receipt{uuid.uuid4().hex[:6]}")
    assert copies.template.startswith("test_")
    try:
        hub, desk = copies.create("hub"), copies.create("desk")
        transport = CopyTransport(copies, hub)
        with copies.on(hub):
            user = get_user_model().objects.create_superuser("receipt-owner", password="synthetic-only")
            case = Proceeding.objects.create(code="C1", title="Receipt sync")
            data = fixtures.with_attachment("Receipt sync", "<pair@example.invalid>", b"Receipt contents", "note.txt")
            first = ingest(user, data, code=case.code, received_from="First mailbox")
            mail = message(first.label)
            item = mail.correspondence.evidence_item
            ingest(user, data, code=case.code, attach_to=item, received_from="Second mailbox")
            parent = item.acquisitions.get(received_from="Second mailbox")
            locator = FamilyLink.objects.get(parent_version=mail.native_version).locator
            args = dict(actor=user, proceeding=case, parent_request_id=parent.request_id, locator=locator)
            preview = attachment_repair.preview_attachment_repair(**args)
            result = attachment_repair.confirm_attachment_repair(**args, token=preview["token"], reason="Verified receipt")
            row = AttachmentReceiptCorrection.objects.get(pk=result["correction_id"])
            before_ids = row.parent_acquisition_id, row.child_acquisition_id
            parent_key, child_key = parent.request_id, row.child_acquisition.request_id
            _, pairing = SyncPairingCode.issue(user, "Receipt test")

        with copies.on(desk):
            local = get_user_model().objects.create_superuser("receipt-owner", password="synthetic-only")
            with connection.cursor() as cur:
                cur.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), 10000)",
                            [Acquisition._meta.db_table])
            client.pair_with_hub(HUB_URL, pairing, "Receipt desk", local, transport=transport)
            for _ in range(2):
                synced = client.sync_once(user=local, transport=transport)
                assert synced["status"] == SyncPeer.Status.SYNCED, synced
            decision, = AttachmentReceiptCorrection.objects.all()
            assert str(decision.pk) == result["correction_id"]
            assert decision.parent_acquisition_id != before_ids[0]
            assert decision.child_acquisition_id != before_ids[1]
            assert (decision.parent_acquisition.request_id, decision.child_acquisition.request_id) == (parent_key, child_key)
            assert decision.actor == local and decision.reason == "Verified receipt"
            repeated = attachment_repair.preview_attachment_repair(
                actor=local, proceeding=decision.proceeding, parent_request_id=parent_key, locator=locator,
            )
            assert repeated["status"] == "already_correct", repeated
            assert "token" not in repeated
    finally:
        copies.drop()
