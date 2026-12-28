"""Regression tests for defects the S5 randomised test found (test_sync_s5_random.py). Synthetic data only.

- A desktop that deleted a row while another copy edited it could never receive the row the hub kept: its own
  tombstone held the row's sync id, every pull of that page failed, and the desktop stayed in "Sync incomplete".
- Two copies that both deleted the same saved view kept their own deletion times for ever: the copies never matched.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import SavedEvidenceView
from caseorg_core.sync import applier, registry, serializer
from caseorg_core.sync.identity import suppress_change_capture, uuid_for
from caseorg_core.sync.models import SyncChange, SyncIdentity
from caseorg_core.tasks.models import Task

from .test_sync_saved_views import _change, _push, _view, case, staff, token  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db


def _hub_task(user):
    """A task as if it arrived from the hub (no local insert in this copy's outbox)."""
    with suppress_change_capture():
        proceeding = Proceeding.objects.create(code="S5F", court_file_number="F-S5F", court="Test court", title="S5")
        return Task.objects.create(proceeding=proceeding, title="Kept by the hub", created_by=user)


def test_a_row_this_copy_deleted_comes_back_when_the_hub_kept_it(staff):
    task = _hub_task(staff.user)
    kept = _change(task, title="Edited on another copy")
    task.delete()  # deleted here while another copy edited it; the hub kept the edited row (a conflict there)
    assert SyncIdentity.objects.filter(uuid=kept["uuid"], deleted_at__isnull=False).exists()

    summary = applier.apply_batch([kept], default_user=staff.user, pushed_through=serializer.latest_cursor())
    assert summary["applied"] == 1 and summary["errors"] == [], summary
    back = Task.objects.get(title="Edited on another copy")
    assert str(uuid_for(back)) == kept["uuid"]
    assert not SyncChange.objects.filter(row_uuid=kept["uuid"], op="U").exists()  # not echoed back


def test_a_delete_made_after_the_push_pass_is_sent_before_the_row_comes_back(staff):
    task = _hub_task(staff.user)
    kept = _change(task, title="Edited on another copy")
    pushed_through = serializer.latest_cursor()
    task.delete()  # the user deleted it while this sync was running: the delete has not been sent yet
    summary = applier.apply_batch([kept], default_user=staff.user, pushed_through=pushed_through)
    assert summary["applied"] == 0 and len(summary["errors"]) == 1, summary
    assert not Task.objects.filter(title="Edited on another copy").exists()


def test_the_earlier_of_two_deletions_wins_everywhere(staff, token, case):
    model = SavedEvidenceView
    now = timezone.now()
    early, late = now - timedelta(minutes=5), now
    attname = "deleted_at"
    assert registry.keep_tombstone(model, {attname: late}, {attname: early, "name": "A"}) == {attname: early,
                                                                                               "name": "A"}
    assert registry.keep_tombstone(model, {attname: early}, {attname: late, "name": "B"}) == {}
    assert registry.keep_tombstone(model, {attname: early}, {attname: None, "name": "C"}) == {attname: early,
                                                                                              "name": "C"}

    view = _view(staff.user, case, "Deleted on both")
    SavedEvidenceView.objects.filter(pk=view.pk).update(deleted_at=late, name="Deleted on the hub")
    view.refresh_from_db()
    cursor = serializer.latest_cursor()
    later = _change(view, deleted_at=(late + timedelta(minutes=1)).isoformat(), name="Deleted later")
    body = _push(token, [later], cursor)
    assert body["applied"] == 0 and body["skipped"] == 1, body
    view.refresh_from_db()
    assert view.deleted_at == late and view.name == "Deleted on the hub"

    earlier = _change(view, deleted_at=early.isoformat(), name="Deleted first on the desktop")
    body = _push(token, [earlier], cursor)
    assert body["applied"] == 1 and not body["conflicts"], body
    view.refresh_from_db()
    assert view.deleted_at == early and view.name == "Deleted first on the desktop"
