"""Why a person matters, written on a server and a paired desktop while apart. Synthetic data only.

Two real databases (``sync.s5_testing``): the desktop runs the real client against the server's real sync views.
"""

import uuid
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases import merge
from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.sync import client, conflicts
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncConflict, SyncPairingCode, SyncPeer
from caseorg_core.sync.s5_testing import HUB_URL, Copies, CopyTransport

from . import case_note
from .models import CasePersonNote, CaseRole


@pytest.fixture
def pair(transactional_db):
    """A paired server and desktop that both hold the case and its two people, and no note yet."""
    copies = Copies(f"why{uuid.uuid4().hex[:6]}")
    try:
        hub, desk = copies.create("hub"), copies.create("desk")
        for copy, name in ((hub, "office"), (desk, "laptop")):  # the local account has a name of its own
            with copies.on(copy):
                copy.user = get_user_model().objects.create_superuser(name, password="a-long-test-password")
        with copies.on(hub):
            case = Proceeding.objects.create(code="WHY", court_file_number="F-WHY", court="Test court", title="Why")
            for name in ("Owen Tran", "O. Tran"):
                CaseRole.objects.create(proceeding=case, role="witness",
                                        party=Party.objects.create(name=name, kind="person"))
            _, code = SyncPairingCode.issue(hub.user, "Laptop")
        transport = CopyTransport(copies, hub)

        def sync():
            with copies.on(desk):
                out = client.sync_once(user=desk.user, transport=transport)
                assert out["status"] == SyncPeer.Status.SYNCED, out
                return out

        with copies.on(desk):
            client.pair_with_hub(HUB_URL, code, "Laptop", desk.user, transport=transport)
        sync()
        yield SimpleNamespace(on=copies.on, hub=hub, desk=desk, both=(hub, desk), sync=sync)
    finally:
        copies.drop()


def write(pair, copy, why, was="", name="Owen Tran", **extra):
    with pair.on(copy):
        case_note.save(proceeding=Proceeding.objects.get(), person=Party.objects.get(name=name).pk, why=why, was=was,
                       user=copy.user, **extra)


def notes(pair, copy):
    """{sync id: (whose, text)}"""
    with pair.on(copy):
        return {str(uuid_for(n)): (n.party.name, n.why) for n in CasePersonNote.objects.select_related("party")}


def shown(pair, copy, name="Owen Tran"):
    with pair.on(copy):
        found = case_note.payload(Proceeding.objects.get(), Party.objects.get(name=name).pk)
        return found["text"], [n["text"] for n in found["from_merged"]]


def settle(pair):
    for _ in range(3):
        pair.sync()


def pending(pair):
    with pair.on(pair.hub):
        return list(SyncConflict.objects.filter(status="pending"))


@pytest.mark.parametrize("choice, wins", [("keep_server", "From the office"), ("apply_desktop", "From the laptop")])
def test_two_texts_written_apart_become_one_row_and_a_conflict(pair, choice, wins):
    write(pair, pair.hub, "From the office")
    write(pair, pair.desk, "From the laptop")
    settle(pair)
    assert notes(pair, pair.hub) == notes(pair, pair.desk)
    assert list(notes(pair, pair.hub).values()) == [("Owen Tran", "From the office")]
    [conflict] = pending(pair)
    assert (conflict.server_fields["why"], conflict.desktop_fields["why"]) == ("From the office", "From the laptop")
    with pair.on(pair.hub):
        conflicts.resolve(conflict.pk, choice, pair.hub.user)
    settle(pair)
    assert notes(pair, pair.hub) == notes(pair, pair.desk)
    assert list(notes(pair, pair.hub).values()) == [("Owen Tran", wins)] and pending(pair) == []


def test_the_same_text_on_both_simply_agrees(pair):
    write(pair, pair.hub, "Told the crew to stop")
    write(pair, pair.desk, "Told the crew to stop")
    settle(pair)
    assert notes(pair, pair.hub) == notes(pair, pair.desk) and len(notes(pair, pair.hub)) == 1
    assert pending(pair) == []
    # And from then on it is one text: an edit on either side reaches the other.
    write(pair, pair.desk, "Told the crew to stop, twice", "Told the crew to stop")
    settle(pair)
    assert shown(pair, pair.hub) == shown(pair, pair.desk) == ("Told the crew to stop, twice", [])
    assert pending(pair) == []


def test_a_note_left_on_a_merged_record_arrives_beside_the_kept_one(pair):
    write(pair, pair.hub, "Mine")
    write(pair, pair.hub, "Theirs", name="O. Tran")
    with pair.on(pair.hub):
        merge.merge(merged=Party.objects.get(name="O. Tran"), kept=Party.objects.get(name="Owen Tran"),
                    user=pair.hub.user)
    settle(pair)
    assert shown(pair, pair.hub) == shown(pair, pair.desk) == ("Mine", ["Theirs"])
    with pair.on(pair.desk):
        left = CasePersonNote.objects.get(why="Theirs").pk
    write(pair, pair.desk, "Mine\n\nTheirs", "Mine", added=left)
    settle(pair)
    assert shown(pair, pair.hub) == shown(pair, pair.desk) == ("Mine\n\nTheirs", [])
    assert pending(pair) == []


def test_a_merge_here_and_a_note_written_apart_keep_both_and_sync_goes_on(pair):
    """The server merges away the person with the only note while the desktop writes one for the person kept."""
    write(pair, pair.hub, "Theirs", name="O. Tran")
    settle(pair)
    with pair.on(pair.hub):
        merge.merge(merged=Party.objects.get(name="O. Tran"), kept=Party.objects.get(name="Owen Tran"),
                    user=pair.hub.user)
    write(pair, pair.desk, "From the laptop")
    settle(pair)
    assert shown(pair, pair.hub) == shown(pair, pair.desk) == ("From the laptop", ["Theirs"])
    assert notes(pair, pair.hub) == notes(pair, pair.desk) and pending(pair) == []
