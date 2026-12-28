from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .models import UseGrant, UseGrantChange


def test_filing_history_is_limited_to_visible_receipt_and_case(client, user):
    case = Proceeding.objects.get(code="C1")
    other = Proceeding.objects.get(code="C2")
    item, version, receipt = make_source(user, case, "EV-9121", [("Filing", "embedded")])
    hidden = grant(user, other, item, version.blob)
    other_grant = UseGrant.objects.create(acquisition=receipt, proceeding=other)
    for permission in (receipt.grants.get(proceeding=case), hidden.grants.get(), other_grant):
        UseGrantChange.objects.create(grant=permission, to_status=permission.status, changed_by=user,
                                      changed_at=timezone.now(), reason="private test reason")
    url = f"/api/proceedings/C1/evidence/{item.label}"
    receipts = client.get(url).json()["acquisitions"]
    assert [row["id"] for row in receipts] == [receipt.pk]
    permission, = receipts[0]["grants"]
    change, = permission["history"]
    assert change["id"] == receipt.grants.get(proceeding=case).changes.get().id
    assert change["changed_by"] == user.username
    assert "reason" not in change
    receipt.grants.filter(proceeding=case).update(status=UseGrant.Status.REVOKED)
    assert client.get(url).status_code == 404


def test_item_level_move_is_separate_from_receipt_and_hides_destination(client, user):
    from caseorg_core import audit
    from caseorg_core.audit import actions
    from caseorg_core.documents import placement

    case = Proceeding.objects.get(code="C1")
    other = Proceeding.objects.get(code="C2")
    item, _, receipt = make_source(user, case, "EV-9122", [("Placement", "embedded")])
    placement.place(case, item, "working", user=user)
    audit.record(user, actions.EVIDENCE_MOVED, proceeding=case, target=item, detail={"to": other.code})
    audit.record(user, actions.EVIDENCE_MOVED, proceeding=other, target=item)
    result = client.get(f"/api/proceedings/C1/evidence/{item.label}").json()
    assert result["filing_record"]["placement"] == "working"
    events = result["filing_record"]["events"]
    assert [e["action"] for e in events] == [actions.EVIDENCE_PLACED, actions.EVIDENCE_MOVED]
    assert set(events[1]) == {"id", "actor_label", "action", "at"}
    assert result["acquisitions"][0]["recorded_by"] == user.username
    assert result["acquisitions"][0]["grants"][0]["history"] == []


def test_item_review_hides_other_case_and_inaccessible_version(client, user):
    from caseorg_core.review.models import ReviewDecision

    case = Proceeding.objects.get(code="C1")
    other = Proceeding.objects.get(code="C2")
    item, version, _ = make_source(user, case, "EV-9123", [("Visible review", "embedded")])
    _, private_version, _ = make_source(user, other, item.label, [("Other", "embedded")], blob_seed="distinct")
    now = timezone.now()
    decisions = [ReviewDecision.objects.create(item=item, version=v, proceeding=c, reviewer=user, reviewed_at=now,
                                              relevance="relevant", rationale="private words")
                 for c, v in ((case, version), (other, None), (case, private_version))]
    record = client.get(f"/api/proceedings/C1/evidence/{item.label}").json()["filing_record"]
    assert [row["id"] for row in record["reviews"]] == [decisions[0].pk]
    assert "private words" not in str(record)
