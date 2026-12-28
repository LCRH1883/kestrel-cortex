"""Notes on two copies: the same link made on both, a link made again, and a note's date. Synthetic data only."""

import pytest

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.drafts import services
from caseorg_core.drafts.apps import DATED_NOTES_CAPABILITY
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.sync import applier, hooks
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.test_sync_tags import _incoming, _push, token, user  # noqa: F401
from caseorg_legal.arguments.api_records import set_link
from caseorg_legal.arguments.models import RecordLink

pytestmark = pytest.mark.django_db


@pytest.fixture
def linked(user):  # noqa: F811
    case = Proceeding.objects.create(code="NS1", court_file_number="F-NS1", court="Test court", title="Notes")
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A2", title="Synthetic claim")
    note = services.create_document(proceeding=case, user=user, title="Call", content="Text\n",
                                    origin=WorkingDocument.Origin.BLANK)
    set_link(user, case, ("draft", note), ("claim", claim), linked=True)
    return RecordLink.objects.get()


def test_a_desktop_takes_the_servers_copy_of_a_link_it_also_made(user, linked):  # noqa: F811
    incoming = _incoming(linked)
    summary = applier.apply_batch([incoming], default_user=user)
    assert summary["applied"] == 1 and not summary.get("errors"), summary
    assert RecordLink.objects.count() == 1 and str(uuid_for(linked)) == incoming["uuid"]


def test_the_server_keeps_its_own_link_and_the_next_sync_finishes(linked, token):  # noqa: F811
    mine = str(uuid_for(linked))
    twin = _incoming(linked)
    body = _push(token, [twin])
    assert body["applied"] == 0 and "this link between two records" in body["errors"][0]["detail"], body
    # The desktop has now taken the server's id with its pull, and sends its row again under it.
    body = _push(token, [{**twin, "uuid": mine}])
    assert body["errors"] == [] and not body.get("conflicts"), body
    assert RecordLink.objects.count() == 1 and str(uuid_for(linked)) == mine


def test_a_link_taken_off_and_made_again_between_syncs_is_not_lost(linked, token):  # noqa: F811
    again = _incoming(linked)
    gone = {"seq": 2, "op": "D", "table": again["table"], "model": again["model"], "uuid": str(uuid_for(linked))}
    _push(token, [again, gone])
    body = _push(token, [again])
    assert body["applied"] == 1 and body["errors"] == [], body
    assert str(uuid_for(RecordLink.objects.get())) == again["uuid"]


def test_a_dated_note_waits_for_a_copy_that_knows_dates():
    def change(**fields):
        return {"model": "drafts.WorkingDocument", "fields": fields}

    older = set(hooks.capabilities()) - {DATED_NOTES_CAPABILITY}
    assert not hooks.supports_batch([change(noted_at="2026-03-03T09:30:00Z")], older)
    assert hooks.supports_batch([change(noted_at=None), change(title="Call")], older)
    assert hooks.supports_batch([change(noted_at="2026-03-03T09:30:00Z")], older | {DATED_NOTES_CAPABILITY})
