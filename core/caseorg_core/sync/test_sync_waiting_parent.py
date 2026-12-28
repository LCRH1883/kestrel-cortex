"""A pulled row whose required parent is not on this copy yet: same batch (the parent a snapshot, applied after
plain rows), the parent in a later batch, the parent never arriving. Synthetic data only."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.sync import applier, client, hooks, rows
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncConflict, SyncPeer
from caseorg_core.sync.s3_testing import ReplayTransport, wipe_synced_rows
from caseorg_core.sync.test_sync_s3 import BLOCK, HELLO_OK, V1, _pair_spoke

pytestmark = pytest.mark.django_db


class SyntheticSnapshot:
    """Marks every parent change as a snapshot (so the applier runs it after plain rows); applies it normally."""

    @staticmethod
    def requires_snapshot(fields):
        return False

    @staticmethod
    def included_in_snapshot(obj):
        return False

    @staticmethod
    def prepare(obj, event, policy, uuids, change):
        change["snapshot"] = {"synthetic": True}
        return True

    @staticmethod
    def receive(pk, uid, values, change, users, policy):
        return False


@pytest.fixture
def owner():
    return get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")


@pytest.fixture
def snapshot_parent(monkeypatch):
    monkeypatch.setitem(hooks._SNAPSHOTS, Proceeding, SyntheticSnapshot)


def _change(obj, seq, **extra) -> dict:
    model = type(obj)
    return {"seq": seq, "op": "U", "table": model._meta.db_table, "model": model._meta.label,
            "uuid": str(uuid_for(obj)), "fields": rows.encode_row(obj, rows.UuidCache()), **extra}


@pytest.fixture
def pair():
    """The hub's changes for a case (sent as a snapshot) and a claim in it; then this copy is emptied."""
    case = Proceeding.objects.create(code="WP1", court_file_number="F-WP1", court="Test court", title="WP1")
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Synthetic claim")
    parent = _change(case, 2, snapshot={"synthetic": True})
    child = _change(claim, 1)
    wipe_synced_rows()
    assert not Proceeding.objects.exists()
    return parent, child


def test_a_child_waits_for_its_snapshot_parent_in_the_same_batch(owner, snapshot_parent, pair):
    parent, child = pair
    # Sorted, the snapshot parent runs last: the claim finds no case on the first pass and is retried after it.
    assert applier.upsert_order(Proceeding, parent) > applier.upsert_order(ClaimIssue, child)
    result = applier.apply_batch([child, parent], default_user=owner)
    assert result["applied"] == 2 and result["skipped"] == 0 and not result["errors"], result
    assert ClaimIssue.objects.get().proceeding == Proceeding.objects.get()


# --------------------------------------------------------------------------- across pages and pulls


class Pages(ReplayTransport):
    """A hub whose change feed is a list of pages, served by the ``since`` cursor (page n ends at cursor n + 1)."""

    def __init__(self, pages: list[list[dict]]):
        super().__init__({f"POST {V1}/hello": HELLO_OK, f"POST {V1}/labels/reserve": BLOCK})
        self.pages = pages

    def request_json(self, method, url, *, token=None, body=None):
        if urlsplit(url).path == f"{V1}/changes":
            since = int(parse_qs(urlsplit(url).query).get("since", ["0"])[0])
            changes = self.pages[since] if since < len(self.pages) else []
            nxt = min(since + 1, len(self.pages)) if since < len(self.pages) else since
            return 200, {"changes": changes, "has_more": nxt < len(self.pages), "next_cursor": nxt,
                         "blob_hashes": []}
        return super().request_json(method, url, token=token, body=body)


def _held():
    return SyncConflict.objects.filter(device__isnull=True, op="U", changed_fields__0__startswith=applier.WAITS)


def _cursor() -> int:
    return SyncPeer.objects.get().last_cursor


def test_a_parent_on_a_later_page_of_the_same_pull_releases_the_held_row(owner, snapshot_parent, pair):
    parent, child = pair
    _pair_spoke(owner)
    result = client.pull_once(user=owner, transport=Pages([[child], [parent]]))
    assert result["status"] == "synced" and not result["errors"], result
    assert result["held"] == 1 and _cursor() == 2
    assert ClaimIssue.objects.get().proceeding == Proceeding.objects.get()
    (held,) = _held()
    assert held.status == SyncConflict.Status.KEEP_SERVER and held.resolved_at is not None


def test_a_held_row_never_blocks_the_cursor_and_a_later_pull_releases_it(owner, snapshot_parent, pair):
    parent, child = pair
    _pair_spoke(owner)
    first = client.pull_once(user=owner, transport=Pages([[child]]))
    assert first["status"] == "synced" and not first["errors"] and first["held"] == 1, first
    assert _cursor() == 1 and not ClaimIssue.objects.exists()
    (held,) = _held().filter(status=SyncConflict.Status.PENDING)
    assert held.changed_fields == [f"waits:cases.Proceeding:{parent['uuid']}"]
    # The next pull brings the parent: the held claim is added and its record closed.
    second = client.pull_once(user=owner, transport=Pages([[child], [parent]]))
    assert second["status"] == "synced" and not second["errors"], second
    assert _cursor() == 2 and ClaimIssue.objects.get().title == "Synthetic claim"
    held.refresh_from_db()
    assert held.status == SyncConflict.Status.KEEP_SERVER


def test_a_parent_that_never_arrives_stays_visible_in_settings_with_no_choice(owner, snapshot_parent, pair):
    _parent, child = pair
    _pair_spoke(owner)
    for _ in range(2):
        result = client.pull_once(user=owner, transport=Pages([[child]]))
        assert result["status"] == "synced" and not result["errors"], result
    assert _cursor() == 1 and _held().filter(status=SyncConflict.Status.PENDING).count() == 1
    api = APIClient()
    api.force_authenticate(owner)
    (row,) = api.get("/api/settings/sync/conflicts").json()["conflicts"]
    assert row["kind"] == "waiting_parent" and row["waiting_for"] == "proceeding"
    assert row["can_keep_server"] is False and row["can_apply_desktop"] is False
    assert row["changed_fields"] == [] and row["server_fields"] == {}
    res = api.post(f"/api/settings/sync/conflicts/{row['id']}/resolve", {"choice": "keep_server"}, format="json")
    assert res.status_code == 400 and "added by itself" in res.json()["detail"]
    assert _held().get().status == SyncConflict.Status.PENDING


def test_a_newer_change_for_the_row_replaces_or_closes_the_held_one(owner, snapshot_parent, pair):
    parent, child = pair
    newer = {**child, "seq": 3, "fields": {**child["fields"], "title": "Renamed claim"}}
    assert applier.apply_batch([child], default_user=owner)["held"] == 1
    # A newer change that still lacks its parent replaces the held one; an older one does not.
    assert applier.apply_batch([newer], default_user=owner)["held"] == 1
    assert applier.apply_batch([child], default_user=owner)["held"] == 1
    (held,) = _held()
    assert held.server_fields["change"]["fields"]["title"] == "Renamed claim"
    # The parent and an even newer change arrive together: the newest applies and the held record closes.
    newest = {**child, "seq": 4, "fields": {**child["fields"], "title": "Final claim"}}
    result = applier.apply_batch([newest, parent], default_user=owner)
    assert not result["errors"] and result["held"] == 0, result
    assert ClaimIssue.objects.get().title == "Final claim"
    held.refresh_from_db()
    assert held.status == SyncConflict.Status.KEEP_SERVER
