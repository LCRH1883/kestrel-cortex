"""Two records of one person merged on a server or a paired desktop while the other copy adds the same contact detail,
event role or chat colour. Synthetic data only.

Every story ends by comparing the rows both copies hold (whose, value, sync id), not only that sync says it succeeded.
"""

import pytest
from django.db import connection

from caseorg_core.cases import merge
from caseorg_core.cases.models import Party, PartyIdentifier, PartyMerge, Proceeding
from caseorg_core.chats.models import ChatPersonColour
from caseorg_core.chronology.models import Event, EventLink, EventRole
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncPeer

from .test_note_sync import pair, pending  # noqa: F401


def contact(who, note=""):
    return PartyIdentifier.objects.create(party=who, kind="email", value="owen@example.com", note=note)


def event_role(who, note=""):
    return EventRole.objects.create(event=Event.objects.get(), party=who, role="actor", note=note)


def colour(who, note="blue"):
    return ChatPersonColour.objects.create(proceeding=Proceeding.objects.get(), party=who, colour=note)


ROWS = {  # make one, its model, the field that may differ, two values for it
    "contact": (contact, PartyIdentifier, "note", "work", "home"),
    "event role": (event_role, EventRole, "note", "drove", "watched"),
    "colour": (colour, ChatPersonColour, "colour", "red", "green"),
}


class Story:
    def __init__(self, pair, name):
        self.pair, self.hub, self.desk = pair, pair.hub, pair.desk
        self.make, self.model, self.field, self.one, self.two = ROWS[name]
        with pair.on(pair.hub):
            event = Event.objects.create(description="Work stopped", date_start="2024-05-08", precision="day",
                                         created_by=pair.hub.user)
            EventLink.objects.create(event=event, proceeding=Proceeding.objects.get())
            self.make(Party.objects.get(name="O. Tran"))
        pair.sync()
        assert self.same() == ["O. Tran"]

    def add(self, copy, *value, name="Owen Tran"):
        with self.pair.on(copy):
            self.make(Party.objects.get(name=name), *value)

    def remove(self, copy, name="O. Tran"):
        with self.pair.on(copy):
            self.rows().get(party__name=name).delete()

    def merge(self, copy):
        with self.pair.on(copy):
            merge.merge(merged=Party.objects.get(name="O. Tran"), kept=Party.objects.get(name="Owen Tran"),
                        user=copy.user)

    def undo(self, copy):
        with self.pair.on(copy):
            merge.undo(record=PartyMerge.objects.get(kind="merge"), user=copy.user)

    def sync(self, told=False, conflicts=0):
        """Sync until in step. ``told``: for a colour, the first sync says that a row was already there, and the next
        one finishes."""
        if told and self.model is ChatPersonColour:
            with pytest.raises(AssertionError):
                self.pair.sync()
            with self.pair.on(self.desk):
                assert "could not be appl" in SyncPeer.objects.get(pk=1).status_detail
        self.pair.sync()
        self.pair.sync()
        assert len(pending(self.pair)) == conflicts

    def rows(self):
        return self.model.objects.exclude(**({"kind": "alias"} if self.model is PartyIdentifier else {}))

    def held(self, copy):
        with self.pair.on(copy):
            return sorted((r.party.name, getattr(r, self.field), str(uuid_for(r)))
                          for r in self.rows().select_related("party"))

    def same(self):
        """Whose rows there are, once both copies are known to hold exactly the same ones."""
        held = self.held(self.hub)
        assert held == self.held(self.desk)
        return [who for who, _, _ in held]


@pytest.fixture(params=ROWS)
def story(request, pair):  # noqa: F811
    return Story(pair, request.param)


def test_the_same_row_added_on_both_copies(story):
    story.add(story.hub)
    story.add(story.desk)
    story.sync(told=True)
    assert story.same() == ["O. Tran", "Owen Tran"]


def test_added_on_both_with_different_text_no_note_is_lost(story):
    story.add(story.hub, story.one)
    story.add(story.desk, story.two)
    words = story.model is not ChatPersonColour  # of two colours the server's is simply kept
    story.sync(told=True, conflicts=int(words))
    if words:
        (conflict,) = pending(story.pair)
        assert (conflict.server_fields["note"], conflict.desktop_fields["note"]) == (story.one, story.two)
    assert story.same() == ["O. Tran", "Owen Tran"]
    assert [value for who, value, _ in story.held(story.desk) if who == "Owen Tran"] == [story.one]


@pytest.mark.parametrize("merged, added", [("desk", "hub"), ("hub", "desk")])
def test_merged_on_one_copy_while_the_other_adds_the_row_then_undone(story, merged, added):
    merged, added = getattr(story, merged), getattr(story, added)
    story.merge(merged)
    story.add(added)
    story.sync(told=True)
    assert story.same() == ["Owen Tran"]
    story.undo(merged)
    story.sync()
    assert story.same() == ["O. Tran"]


def test_merged_on_both_copies(story):
    story.merge(story.hub)
    story.merge(story.desk)
    story.sync(told=True)
    assert story.same() == ["Owen Tran"]


@pytest.mark.parametrize("copy", ["desk", "hub"])
def test_merge_and_undo_with_nothing_else_going_on(story, copy):
    copy = getattr(story, copy)
    story.merge(copy)
    story.sync()
    assert story.same() == ["Owen Tran"]
    story.undo(copy)
    story.sync()
    assert story.same() == ["O. Tran"]


@pytest.mark.parametrize("merged, undone", [("desk", "hub"), ("hub", "desk")])
def test_undone_on_the_other_copy_where_rows_have_other_ids(story, merged, undone):
    merged, undone = getattr(story, merged), getattr(story, undone)
    with story.pair.on(undone), connection.cursor() as cursor:
        for model in (story.model, PartyIdentifier):  # what is made here from now on has ids of its own
            cursor.execute("SELECT setval(pg_get_serial_sequence(%s, 'id'), 5000)", [model._meta.db_table])
    story.merge(merged)
    story.sync()
    with story.pair.on(undone):
        ids = {entry[1] for entry in PartyMerge.objects.get().moved if entry[0] == story.model._meta.label}
        assert not story.model.objects.filter(pk__in=ids).exists()
    story.undo(undone)
    story.sync()
    assert story.same() == ["O. Tran"]
    for copy in story.pair.both:  # the name the merge added is gone again too
        with story.pair.on(copy):
            assert not PartyIdentifier.objects.filter(kind="alias").exists()


@pytest.mark.parametrize("copy, told", [("desk", True), ("hub", False)])
def test_merged_and_undone_before_a_sync_loses_nothing(story, copy, told):
    story.merge(getattr(story, copy))
    story.undo(getattr(story, copy))
    story.sync(told=told)
    assert story.same() == ["O. Tran"]


@pytest.mark.parametrize("copy, told", [("desk", True), ("hub", False)])
def test_removed_and_added_again_before_a_sync_keeps_the_new_one(story, copy, told):
    copy = getattr(story, copy)
    story.remove(copy)
    story.add(copy, story.two, name="O. Tran")
    story.sync(told=told)
    assert story.same() == ["O. Tran"]
    assert story.held(story.hub)[0][1] == story.two
