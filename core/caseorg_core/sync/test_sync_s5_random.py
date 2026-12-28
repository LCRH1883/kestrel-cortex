"""S5: a hub and two desktops make random offline edits, then sync in random orders. Synthetic data only.

Each round every copy makes random edits while apart (tasks, evidence titles, tags and item tags, saved views,
restrictions, privilege assessments, deletes, and one copy deleting a row another copy edits). Then the desktops
sync with the real client against the hub's real views (``s5_testing``), in a random order, until nothing moves.
After every round:

- every copy holds the same rows for every synced model (local models never travel);
- no edit is lost silently: each one is the final value, or is held in a ``SyncConflict``, or its row was deleted
  by a documented rule (a deleted saved view stays deleted, a deleted row is never brought back by an edit);
- a restriction or privilege assessment made on any copy is active on every copy, and a restriction lifted by staff
  on any copy is lifted on every copy, with the same person, time and reason;
- a deleted row never comes back;
- a desktop on an older release (missing a capability) or another sync protocol pauses instead of applying.

``S5_ROUNDS`` (default 3), ``S5_OPS`` (operations per copy per round, default 10, so 30 a round) and ``S5_SEED``
(one seed or a range such as ``100-119``; default two fixed seeds) choose the size. A failure prints the seed: rerun
with ``S5_SEED=<seed>``.
"""

from __future__ import annotations

import os
import random
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import CaseEvidence, EvidenceItem
from caseorg_core.documents.view_models import SavedEvidenceView
from caseorg_core.review.models import ItemTag, PrivilegeAssessment, Restriction, Tag
from caseorg_core.tasks.models import Task

from . import client, hooks, registry, rows
from .identity import uuid_for, uuids_for
from .models import SyncCasePolicy, SyncChange, SyncConflict, SyncPairingCode, SyncPeer
from .s5_testing import HUB_URL, Copies, CopyTransport

ROUNDS = int(os.environ.get("S5_ROUNDS", "3"))
OPS = int(os.environ.get("S5_OPS", "10"))


def _seeds(raw: str) -> list[int]:
    """``S5_SEED``: one seed (``42``) or an inclusive range (``100-119``)."""
    if not raw:
        return [5005, 5117]
    first, _, last = raw.partition("-")
    return list(range(int(first), int(last or first) + 1))


SEEDS = _seeds(os.environ.get("S5_SEED", ""))
VIEWS_CAPABILITY = "evidence-views-v1"


@pytest.fixture
def copies(transactional_db):
    made = Copies(f"s5{uuid.uuid4().hex[:6]}")
    assert made.template.startswith("test_")
    try:
        yield made
    finally:
        made.drop()


# --------------------------------------------------------------------------- the world


class World:
    def __init__(self, copies: Copies, rng: random.Random):
        self.copies, self.rng = copies, rng
        self.hub = copies.create("hub")
        self.desks = [copies.create("a"), copies.create("b")]
        self.all = [self.hub, *self.desks]
        self.transport = CopyTransport(copies, self.hub)
        self.edits: list[tuple] = []  # (copy, label, uuid, field, value) made this round
        self.deleted: set[str] = set()  # uuids removed for good
        self.lifted: dict[str, set[str]] = {}  # restriction uuid -> copies that lifted it
        self.views_tombstoned: set[str] = set()
        self.deleters: dict[str, set[str]] = {}  # uuid -> the copies that deleted it this round
        self.gone: set[str] = set()  # uuids deleted on every copy
        self.fresh: set[str] = set()  # restrictions made this round
        for copy in self.all:
            with copies.on(copy):
                copy.user = get_user_model().objects.create_superuser("s5-owner", password="a-long-test-password")
        with copies.on(self.hub):
            case = Proceeding.objects.create(code="S5", court_file_number="F-S5", court="Test court", title="S5")
            for n in range(4):
                item = EvidenceItem.objects.create(label=f"EV-5{n:03d}", title=f"Item {n}", created_by=self.hub.user)
                CaseEvidence.objects.create(proceeding=case, evidence_item=item)
                Task.objects.create(proceeding=case, title=f"Task {n}", created_by=self.hub.user)
            Tag.objects.create(name="Shared tag")
            self.case_uuid = uuid_for(case)
            SyncCasePolicy.objects.create(proceeding_uuid=self.case_uuid, allow_privileged_sync=True)
        for desk in self.desks:
            with copies.on(self.hub):
                _, code = SyncPairingCode.issue(self.hub.user, desk.name)
            with copies.on(desk):
                client.pair_with_hub(HUB_URL, code, f"Desk {desk.name}", desk.user, transport=self.transport)
                SyncCasePolicy.objects.create(proceeding_uuid=self.case_uuid, allow_privileged_sync=True)
                assert self.sync(desk)["status"] == SyncPeer.Status.SYNCED

    def sync(self, desk) -> dict:
        with self.copies.on(desk):
            return client.sync_once(user=desk.user, transport=self.transport)

    # ----------------------------------------------------------------------- offline edits

    def pick(self, qs):
        objs = list(qs.order_by("pk"))
        return self.rng.choice(objs) if objs else None

    def edit(self, copy, obj, field, value):
        setattr(obj, field, value)
        obj.save()
        self.edits.append((copy.name, obj._meta.label, str(uuid_for(obj)), field, value))

    def offline_op(self, copy, tag: str):
        rng, user = self.rng, copy.user
        case = Proceeding.objects.get(code="S5")
        live_views = SavedEvidenceView.objects.filter(deleted_at=None)
        op = rng.choice(["task_edit", "task_edit", "item_edit", "item_edit", "task_new", "task_delete", "tag_new",
                         "item_tag", "item_tag_delete", "view_new", "view_edit", "view_delete", "restrict", "lift",
                         "privilege"])
        if op == "task_edit" and (task := self.pick(Task.objects.all())):
            self.edit(copy, task, "title", f"Task {tag}")
        elif op == "item_edit" and (item := self.pick(EvidenceItem.objects.all())):
            self.edit(copy, item, "title", f"Item {tag}")
        elif op == "task_new":
            Task.objects.create(proceeding=case, title=f"New task {tag}", created_by=user)
        elif op == "task_delete" and (task := self.pick(Task.objects.all())):
            self.forget(copy, task)
            task.delete()
        elif op == "tag_new":
            Tag.objects.create(name=f"Tag {tag}")
        elif op == "item_tag" and (item := self.pick(EvidenceItem.objects.all())):
            if t := self.pick(Tag.objects.all()):
                ItemTag.objects.get_or_create(item=item, tag=t, proceeding=None, defaults={"added_by": user})
        elif op == "item_tag_delete" and (link := self.pick(ItemTag.objects.all())):
            self.forget(copy, link)
            link.delete()
        elif op == "view_new":
            SavedEvidenceView.objects.create(owner=user, proceeding=case, name=f"View {tag}",
                                             definition={"q": tag}, client_key=uuid.uuid4().hex)
        elif op == "view_edit" and (view := self.pick(live_views)):
            self.edit(copy, view, "name", f"View {tag}")
        elif op == "view_delete" and (view := self.pick(live_views)):
            self.views_tombstoned.add(str(uuid_for(view)))
            view.deleted_at = timezone.now()
            view.save()
        elif op == "restrict" and (item := self.pick(EvidenceItem.objects.all())):
            made = Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, created_by=user,
                                              basis=f"Basis {tag}")
            self.fresh.add(str(uuid_for(made)))
        elif op == "lift" and (r := self.pick(Restriction.objects.filter(
                active=True).exclude(pk__in=[pk for pk, u in uuids_for(Restriction.objects.all()).items()
                                             if str(u) in self.fresh]))):
            self.lifted.setdefault(str(uuid_for(r)), set()).add(copy.name)
            r.active, r.lifted_at, r.lifted_by, r.lift_reason = False, timezone.now(), user, f"Lifted {tag}"
            r.save()
        elif op == "privilege" and (item := self.pick(EvidenceItem.objects.all())):
            PrivilegeAssessment.objects.create(item=item, state=PrivilegeAssessment.State.ASSERTED, reviewer=user,
                                               reviewed_at=timezone.now(), grounds=["litigation"])

    def forget(self, copy, obj):
        row = str(uuid_for(obj))
        self.deleted.add(row)
        self.deleters.setdefault(row, set()).add(copy.name)

    def delete_while_edited(self, tag: str):
        """One copy deletes a task that another copy edits while apart."""
        deleter, editor = self.rng.sample(self.all, 2)
        with self.copies.on(deleter):
            task = self.pick(Task.objects.all())
            if task is None:
                return
            row = str(uuid_for(task))
        with self.copies.on(editor):
            target = Task.objects.filter(pk__in=[pk for pk, u in uuids_for(Task.objects.all()).items()
                                                  if str(u) == row]).first()
            if target is None:
                return
            self.edit(editor, target, "title", f"Edited while deleted {tag}")
        with self.copies.on(deleter):
            task = Task.objects.get(pk=task.pk)
            self.forget(deleter, task)
            task.delete()

    # ----------------------------------------------------------------------- checks

    def snapshot(self, copy) -> dict:
        out = {}
        with self.copies.on(copy):
            for model in registry.identity_models():
                cache = rows.UuidCache()
                objs = list(model._base_manager.all())
                uuids = uuids_for(model._base_manager.all())
                for obj in objs:
                    fields = rows.encode_row(obj, cache)
                    out[(model._meta.label, str(uuids[obj.pk]))] = fields
        return out

    def conflicts(self) -> list[SyncConflict]:
        with self.copies.on(self.hub):
            return list(SyncConflict.objects.select_related("device"))


def _converge(world: World, order: list) -> list[dict]:
    """Sync the desktops in ``order``, then again until a whole pass moves nothing."""
    results = []
    for desk in order:
        results.append(world.sync(desk))
        if os.environ.get("S5_DEBUG"):
            print("SYNC", desk.name, {k: v for k, v in results[-1].items() if v})
    for _ in range(6):
        quiet = True
        for desk in world.rng.sample(world.desks, len(world.desks)):
            result = world.sync(desk)
            results.append(result)
            if os.environ.get("S5_DEBUG"):
                print("SYNC", desk.name, {k: v for k, v in result.items() if v})
            moved = result.get("pushed", 0) + result.get("applied", 0)  # sync's own activity entries too
            quiet = quiet and moved == 0 and result["status"] == SyncPeer.Status.SYNCED
        if quiet:
            return results
    raise AssertionError(f"copies never settled: {results[-2:]}")


def _check_round(world: World, rnd: int):
    hub = world.snapshot(world.hub)
    for desk in world.desks:
        mine = world.snapshot(desk)
        missing = sorted(k for k in hub if k not in mine)
        extra = sorted(k for k in mine if k not in hub)
        differ = sorted(k for k in hub if k in mine and hub[k] != mine[k])
        assert not (missing or extra or differ), (
            f"round {rnd}: desk {desk.name} differs from the hub: missing {[(k, hub[k]) for k in missing[:3]]}, "
            f"extra {[(k, mine[k]) for k in extra[:3]]}, "
            f"different {[(k, hub[k], mine[k]) for k in differ[:3]]}")

    conflicts = world.conflicts()
    held = {(str(c.row_uuid), f, json_value(v)) for c in conflicts for f, v in (c.desktop_fields or {}).items()}
    in_conflict = {str(c.row_uuid) for c in conflicts}
    last = {(copy, label, row, field): value for copy, label, row, field, value in world.edits}  # later edits win
    for (copy, label, row, field), value in last.items():
        final = hub.get((label, row))
        if final is not None and final.get(field) == value:
            continue
        if (row, field, json_value(value)) in held:
            continue
        if label == SavedEvidenceView._meta.label and row in world.views_tombstoned:
            continue  # a deleted view stays deleted, and the deletion's own values win (TOMBSTONE_FIELDS)
        if copy in world.deleters.get(row, ()):
            continue  # the same copy deleted the row after editing it: its delete is what counts
        raise AssertionError(f"round {rnd}: edit lost silently: {copy} set {label} {row} {field}={value!r}; "
                             f"final {final and final.get(field)!r}; deleted by {world.deleters.get(row)}; "
                             f"{_history(world, row, conflicts)}")

    for row in world.deleted:
        if any(k[1] == row for k in hub):
            assert row in in_conflict, f"round {rnd}: deleted {row} is back without a conflict"
    world.gone |= {row for row in world.deleted if not any(k[1] == row for k in hub)}
    for copy in world.all:
        snap = hub if copy is world.hub else world.snapshot(copy)
        back = [k for k in snap if k[1] in world.gone]
        assert not back, f"round {rnd}: {copy.name} brought back deleted rows {back[:3]}"

    for copy in world.all:
        with world.copies.on(copy):
            for r in Restriction.objects.all():
                lifted = str(uuid_for(r)) in world.lifted
                assert r.active is not lifted, f"round {rnd}: restriction {uuid_for(r)} on {copy.name}: {r.active}"
            assert PrivilegeAssessment.objects.count() == sum(
                1 for k in hub if k[0] == PrivilegeAssessment._meta.label)


def _history(world: World, row: str, conflicts) -> str:
    """Each copy's outbox entries and the hub's conflicts for one row, for a failure message."""
    seen = {}
    for copy in world.all:
        with world.copies.on(copy):
            seen[copy.name] = list(SyncChange.objects.filter(row_uuid=row).values_list("seq", "op"))
    mine = [(c.op, c.device and c.device.name, c.status) for c in conflicts if str(c.row_uuid) == row]
    return f"outboxes {seen}; conflicts {mine}"


def json_value(value):
    return value if isinstance(value, str | int | float | bool | type(None)) else repr(value)


def _old_release_pauses(world: World):
    """A desktop without a capability the hub's pending changes need pauses; after updating it catches up."""
    desk = world.rng.choice(world.desks)
    with world.copies.on(world.hub):
        case = Proceeding.objects.get(code="S5")
        owner = get_user_model().objects.get(username="s5-owner")
        SavedEvidenceView.objects.create(owner=owner, proceeding=case, name="Needs the update",
                                         definition={}, client_key=uuid.uuid4().hex)
    with world.copies.on(desk):
        before = SyncPeer.objects.get().last_cursor
        views_before = SavedEvidenceView.objects.count()
    with world.copies.on(world.hub):
        view_seq = SyncChange.objects.filter(table_name=SavedEvidenceView._meta.db_table).latest("seq").seq
    desk.capabilities = [c for c in hooks.capabilities() if c != VIEWS_CAPABILITY]
    try:
        result = world.sync(desk)
    finally:
        desk.capabilities = None
    assert result["status"] == SyncPeer.Status.PAUSED_UPDATE_DESKTOP, result
    with world.copies.on(desk):
        assert SavedEvidenceView.objects.count() == views_before
        assert before <= SyncPeer.objects.get().last_cursor < view_seq  # nothing past the view was acknowledged

    desk.protocol = 99
    try:
        result = world.sync(desk)
    finally:
        desk.protocol = None
    assert result["status"] == SyncPeer.Status.PAUSED_PROTOCOL, result
    with world.copies.on(desk):
        assert SavedEvidenceView.objects.count() == views_before


@pytest.mark.parametrize("seed", SEEDS)
def test_random_offline_edits_converge(copies, seed):
    rng = random.Random(seed)
    try:
        world = World(copies, rng)
        for rnd in range(ROUNDS):
            world.edits, world.fresh, world.deleted, world.deleters = [], set(), set(), {}
            for copy in rng.sample(world.all, len(world.all)):
                with copies.on(copy):
                    for i in range(OPS):
                        world.offline_op(copy, f"{copy.name}{rnd}.{i}")
            if rng.random() < 0.7:
                world.delete_while_edited(f"r{rnd}")
            _converge(world, rng.sample(world.desks, len(world.desks)))
            _check_round(world, rnd)
            if rnd == 0 or rng.random() < 0.3:
                _old_release_pauses(world)
                _converge(world, world.desks)
                _check_round(world, rnd)
    except BaseException:
        print(f"S5 failed with S5_SEED={seed} (rounds {ROUNDS}, ops {OPS})")
        raise
