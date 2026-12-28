"""Rule 4 of ``shared_items``: one email saved separately in two cases, so the files differ. Made-up mail only."""

import io
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents import shared_items, transfer, trash
from caseorg_core.documents.models import EvidenceItem, UseGrant
from caseorg_core.documents.tests import client  # noqa: F401 - fixture
from caseorg_core.review.models import Restriction

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def user(client):  # noqa: F811
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def c1(user):
    return Proceeding.objects.get(code="C1")


@pytest.fixture
def c3(user):
    return Proceeding.objects.get(code="C3")


def mail(user, case, *changes, data=None):
    """The email as ``case`` saved it: another mail program adds its own line, so the file differs."""
    given, data = data, data or fixtures.email_a()
    for old, new in changes:
        assert old in data
        data = data.replace(old, new)
    if given is None:
        data = b"X-Saved-By: " + case.code.encode() + b"\r\n" + data
    out = import_mail_file(user=user, stream=io.BytesIO(data), filename="message.eml", request_id=uuid.uuid4().hex,
                           options=MailOptions(proceeding=case))
    return Correspondence.objects.get(evidence_item__proceeding=case, evidence_item__label=out.label).evidence_item


def mark_as_evidence(client, case, item):  # noqa: F811
    res = client.patch(f"/api/proceedings/{case.code}/correspondence/{item.label}/evidence-status",
                       {"in_evidence": True}, format="json")
    assert res.status_code == 200, res.content
    return EvidenceItem.objects.get(proceeding=case, label=res.json()["evidence_label"])


def found(case, item, other):
    return [(m.item.pk, m.basis) for m in shared_items.in_case(case, item, other)]


def test_an_email_saved_separately_in_both_cases_is_the_same_email(user, c1, c3):
    here, there = mail(user, c1), mail(user, c3)
    assert found(c1, here, c3) == [(there.pk, "same_email")]
    assert found(c3, there, c1) == [(here.pk, "same_email")]
    assert shared_items.basis_label("same_email", c3) == "Same email, saved separately"
    (match,) = shared_items.in_case(c1, here, c3)
    assert not match.other_version, "its files always differ: that is not another version"
    # The file itself is not there, so sending it is not refused as "already there".
    assert not match.has_newest
    assert transfer.send_to_case(c1, c3, [here.label], user=user)["already"] == []


def test_the_very_same_file_is_still_called_the_same_file(user, c1, c3):
    data = fixtures.email_a()  # built once: each build has its own part separators
    here, there = mail(user, c1, data=data), mail(user, c3, data=data)
    assert found(c1, here, c3) == [(there.pk, "same_file")]


@pytest.mark.parametrize("change", [
    (fixtures.NORTHGATE.split("<")[1].split("@")[0].encode() + b"@", b"someone.else@"),
    (b"16:05:00", b"16:06:00"),
    (b"Message-ID: ", b"X-Old-ID: "),
], ids=["other sender", "other time", "no message ID"])
def test_all_three_values_must_agree(user, c1, c3, change):
    here = mail(user, c1)
    mail(user, c3, change)
    assert found(c1, here, c3) == []


def test_an_evidence_copy_uses_its_original_only_while_that_is_visible(client, user, c1, c3):  # noqa: F811
    here, there = mail(user, c1), mail(user, c3)
    copy, copy_there = mark_as_evidence(client, c1, here), mark_as_evidence(client, c3, there)
    # Evidence is matched with evidence and correspondence with correspondence.
    assert found(c1, copy, c3) == [(copy_there.pk, "same_email")]
    assert found(c1, here, c3) == [(there.pk, "same_email")]
    UseGrant.objects.filter(proceeding=c3, acquisition__evidence_item=there).update(status=UseGrant.Status.REVOKED)
    assert found(c1, copy, c3) == [], "the copy is visible there, but not the message that says what it is"
    assert found(c3, copy_there, c1) == []


@pytest.mark.parametrize("how", ["sealed", "withdrawn", "trashed"])
def test_hidden_on_either_side_matches_nothing(user, c1, c3, how):
    here, there = mail(user, c1), mail(user, c3)

    def hide(case, item):
        if how == "sealed":
            Restriction.objects.create(item=item, category=Restriction.Category.SEALED, basis="Order", created_by=user)
        elif how == "withdrawn":
            UseGrant.objects.filter(proceeding=case, acquisition__evidence_item=item).update(
                status=UseGrant.Status.REVOKED)
        else:
            trash.trash(case, item, reason="", user=user)

    assert found(c1, here, c3)
    hide(c3, there)
    assert found(c1, here, c3) == [] and found(c3, there, c1) == []


def test_queries_do_not_grow_with_the_mail(user, c1, c3):
    def add(n):
        change = (b"16:05:00", f"16:05:{n:02}".encode())
        ident = (fixtures.ID_A.strip("<>").encode(), f"made-up-{n}@example.invalid".encode())
        mail(user, c3, change, ident)
        return mail(user, c1, change, ident)

    def count(items):
        with CaptureQueriesContext(connection) as seen:
            assert len(shared_items.matches(c1, items, c3)) == len(items)
        return len(seen)

    items = [add(0)]
    few = count(items)
    items += [add(n) for n in range(1, 5)]
    assert count(items) == few
