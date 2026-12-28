"""Do these two agree? Answers a person gives for two statements of a group. World of ``test_incidents``; made-up data."""

from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.chronology.models import EventAccount
from caseorg_core.documents.models import UseGrant
from caseorg_core.sync import client, hooks, serializer
from caseorg_core.sync.export_scope import ExportScope
from caseorg_core.sync.models import SyncChange, SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport

from .models import StatementComparison, StatementPairAnswer
from .test_comparisons import GROUPS
from .test_incidents import _acc, _source, get, w  # noqa: F401  (w is the fixture)


@pytest.fixture
def g(w):  # noqa: F811
    """A group of three statements in case I1, each on a passage of its own."""
    user, event = w["user"], w["later_acc"].event
    sources = [_source(user, f"EV-Q{n}", [w["i1"]]) for n in range(3)]
    accounts = [_acc(user, event, source) for source in sources]
    group = StatementComparison.objects.create(proceeding=w["i1"], title="When did it stop", account_count=3,
                                               created_by=user)
    group.accounts.set(accounts)
    return {**w, "group": group, "accounts": accounts, "sources": sources, "path": f"{GROUPS}/{group.pk}"}


def seen(g):
    """What the page holds: the quotes' fingerprints by statement."""
    return {row["id"]: row["quote_hash"] for row in get(g["client"], g["path"])["rows"]}


def say(g, first, second, answer, reason="", hashes=None, path=None):
    hashes = hashes or seen(g)
    return g["client"].post(f"{path or g['path']}/answers", {
        "first": first, "second": second, "answer": answer, "reason": reason,
        "quote_hashes": [hashes.get(first, "0" * 64), hashes.get(second, "0" * 64)]}, format="json")


def test_an_answer_is_kept_with_who_when_and_why_and_the_newest_counts(g):
    a, b, _ = (x.pk for x in g["accounts"])
    assert get(g["client"], g["path"])["answers"] == [], "nothing is answered by itself"
    assert say(g, a, b, "agrees", " Same day. ").status_code == 201
    # Asked the other way round, it is the same pair.
    assert say(g, b, a, "conflicts", "One says noon").status_code == 201
    newest, earlier = get(g["client"], g["path"])["answers"]
    assert (newest["first"], newest["second"], newest["answer"], newest["reason"]) == (b, a, "conflicts", "One says noon")
    assert (earlier["first"], earlier["second"], earlier["answer"], earlier["reason"]) == (a, b, "agrees", "Same day.")
    assert newest["by"] == "incidents" and newest["at"] and not newest["changed"] and not earlier["changed"]


def test_a_quote_that_changed_since_asks_for_a_new_look(g):
    a, b, c = (x.pk for x in g["accounts"])
    say(g, a, b, "agrees")
    say(g, c, b, "conflicts")
    old = seen(g)
    source = g["sources"][0]
    source.quote = "Passage as corrected"
    source.save()
    by_pair = {frozenset((r["first"], r["second"])): r["changed"] for r in get(g["client"], g["path"])["answers"]}
    assert by_pair == {frozenset((a, b)): True, frozenset((b, c)): False}
    # The page was open while the quote changed: nothing is saved on words the person did not read.
    refused = say(g, b, a, "agrees", hashes=old)
    assert refused.status_code == 409
    assert refused.json() == {"detail": "A quote changed. Look again.", "code": "quote_changed"}
    assert StatementPairAnswer.objects.count() == 2
    assert say(g, b, a, "agrees").status_code == 201
    assert not get(g["client"], g["path"])["answers"][0]["changed"]


def test_only_two_statements_of_this_group_in_this_case(g):
    a, b, _ = (x.pk for x in g["accounts"])
    hidden = EventAccount.objects.get(event=g["core1"], anchor=g["hidden"]).pk
    foreign = g["later_acc"].pk
    for first, second in ((a, a), (a, hidden), (foreign, b), (a, 10**9)):
        refused = say(g, first, second, "agrees")
        assert refused.status_code == 400
        assert refused.json()["detail"] == "Choose two different statements of this group.", "one answer for all"
    assert say(g, a, b, "maybe").status_code == 400
    assert say(g, a, b, "agrees", "x" * 501).status_code == 400
    # From another case, linked or not, there is nothing to answer.
    assert say(g, a, b, "agrees", path=g["path"].replace("/I1/", "/I2/")).status_code == 404
    assert APIClient().post(f"{g['path']}/answers", {}, format="json").status_code in (401, 403)
    assert not StatementPairAnswer.objects.exists()


def test_a_hidden_statement_hides_every_answer_of_the_group(g):
    a, b, _ = (x.pk for x in g["accounts"])
    say(g, a, b, "conflicts", "Words of the third passage")
    ids, old = set(StatementPairAnswer.objects.values_list("pk", flat=True)), seen(g)
    assert ExportScope(g["user"]).allowed(StatementPairAnswer, ids) == ids
    third = g["sources"][2].version.evidence_item
    UseGrant.objects.filter(proceeding=g["i1"], acquisition__evidence_item=third).update(status="revoked")
    assert get(g["client"], g["path"]) == {"unavailable": True}
    refused = say(g, a, b, "agrees", hashes=old)
    assert refused.status_code == 409 and refused.json()["code"] == "unavailable"
    assert not ExportScope(g["user"]).allowed(StatementPairAnswer, ids)


def test_answers_go_with_their_statement_or_group(g):
    a, b, c = g["accounts"]
    say(g, a.pk, b.pk, "agrees")
    say(g, b.pk, c.pk, "agrees")
    a.delete()
    assert list(StatementPairAnswer.objects.values_list("first_id", "second_id")) == [(b.pk, c.pk)]
    g["group"].delete()
    assert not StatementPairAnswer.objects.exists()


def test_the_number_of_answers_does_not_change_the_number_of_queries(g):
    a, b, c = (x.pk for x in g["accounts"])
    say(g, a, b, "agrees")

    def queries():
        with CaptureQueriesContext(connection) as found:
            get(g["client"], g["path"])
        return len(found)

    one = queries()
    for first, second in ((b, c), (a, c), (c, a), (b, a)):
        say(g, first, second, "conflicts")
    assert queries() == one


def test_an_older_copy_is_asked_to_update_and_loses_no_answer(g):
    older = set(hooks.capabilities()) - {"statement-answers-v1"}
    assert hooks.supports_batch(serializer.export_local_changes(g["user"], since=0)["changes"], older)
    since = SyncChange.objects.latest("seq").seq
    a, b, _ = (x.pk for x in g["accounts"])
    say(g, a, b, "agrees")
    owner = get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")
    device, token = SyncDevice.mint("Older laptop", uuid4(), owner)
    page, hub = f"https://hub.example/api/sync/v1/changes?since={since}&capabilities=", HubTransport()
    status, refusal = hub.request_json("GET", page + ",".join(older), token=token)
    assert status == 409 and refusal["code"] == "update_desktop" and "changes" not in refusal
    device.refresh_from_db()
    assert device.last_cursor == 0, "it does not move past the answer"
    status, batch = hub.request_json("GET", page + ",".join(hooks.capabilities()), token=token)
    assert status == 200 and "analysis.StatementPairAnswer" in {c["model"] for c in batch["changes"]}


def test_an_answer_is_not_sent_to_an_older_server(g):
    since = SyncChange.objects.latest("seq").seq
    a, b, _ = (x.pk for x in g["accounts"])
    say(g, a, b, "agrees")
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid4(),
                                   device_token="synthetic-only", last_pushed_cursor=since)
    hello = "POST /api/sync/v1/hello"
    transport = ReplayTransport({hello: (200, {
        "ok": True, "replica_uuid": str(peer.hub_replica_uuid),
        "sync_capabilities": sorted(set(hooks.capabilities()) - {"statement-answers-v1"})})})
    assert client.push_once(user=g["user"], transport=transport)["status"] == SyncPeer.Status.PAUSED_UPDATE_SERVER
    peer.refresh_from_db()
    assert peer.last_pushed_cursor == since and transport.calls == [hello]
