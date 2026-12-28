import json
from io import StringIO

from django.core.management import call_command

from caseorg_core.correspondence.fixtures import email_d
from caseorg_core.correspondence.models import AttachmentReceiptCorrection
from caseorg_core.correspondence.tests.test_mail import ingest, ingest_shared
from caseorg_core.documents.models import Acquisition, EvidenceItem, FamilyLink, UseGrant
from caseorg_core.extraction.tests import user  # noqa: F401


def test_preview_batch_resumes_by_stable_receipt_and_limits_scope(user):
    raw = email_d()
    first = ingest(user, raw, received_from="First mailbox", rid="test-parent-a")
    item = EvidenceItem.objects.get(label=first.label)
    ingest_shared(user, raw, item, "C2", received_from="Other case", rid="test-parent-b")
    ingest(user, raw, attach_to=item, received_from="Later mailbox", rid="test-parent-c")

    links = list(FamilyLink.objects.values())
    grants = list(UseGrant.objects.values())

    def preview(after=""):
        out = StringIO()
        call_command("preview_attachment_repairs", case="C1", user=user.get_username(), limit=1,
                     after=after, stdout=out)
        return json.loads(out.getvalue())

    # The email includes an embedded email. Step through all visible receipts while
    # checking that the stable cursor always advances and the other case remains absent.
    receipts = []
    page = preview()
    while True:
        assert len(page["receipts"]) == 1
        receipt = page["receipts"][0]
        assert "token" not in json.dumps(receipt)
        receipts.append(receipt)
        cursor = page["next_after"]
        if cursor is None:
            break
        assert cursor == receipt["receipt"]
        page = preview(cursor)
        assert page["receipts"][0]["receipt"] > cursor

    seen = {row["receipt"]: row["occurrences"] for row in receipts}
    assert {"test-parent-a", "test-parent-c"} <= seen.keys()
    assert "test-parent-b" not in seen
    assert any(row["status"] == "eligible" for row in seen["test-parent-c"])
    assert not AttachmentReceiptCorrection.objects.exists()
    assert list(FamilyLink.objects.values()) == links
    assert list(UseGrant.objects.values()) == grants
    assert Acquisition.objects.filter(request_id="test-parent-b").exists()
