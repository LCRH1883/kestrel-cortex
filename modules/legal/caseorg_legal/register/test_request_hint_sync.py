"""A dismissed hint on a server and a paired desktop while apart: one row, no stop, and Undo travels. Made-up mail.

Two real databases (``sync.s5_testing``): the desktop runs the real client against the server's real sync views.
"""

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.sync import hooks, registry
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.people.test_note_sync import pair, pending, settle  # noqa: F401
from caseorg_legal.register import request_hint_api, request_hints
from caseorg_legal.register.request_access import HINTS_CAPABILITY
from caseorg_legal.register.request_models import NotARequest

from .test_request_hint_api import mail

NAME = "register.NotARequest"


@pytest.fixture
def label(pair, monkeypatch):  # noqa: F811
    """An email both copies hold, that seems to ask for something."""
    monkeypatch.setattr(request_hints, "ON", frozenset({"en"}))
    with pair.on(pair.hub):
        label = mail(pair.hub.user, code="WHY")
    settle(pair)
    for copy in pair.both:
        assert hinted(pair, copy) == {label}
    return label


def answer(pair, copy, label, dismissed=True):  # noqa: F811
    with pair.on(copy):
        NotARequest.objects.update_or_create(
            proceeding=Proceeding.objects.get(), evidence_item=EvidenceItem.objects.get(label=label),
            defaults={"dismissed": dismissed, "updated_by": copy.user})


def rows(pair, copy):  # noqa: F811
    with pair.on(copy):
        return {str(uuid_for(row)): row.dismissed for row in NotARequest.objects.all()}


def hinted(pair, copy):  # noqa: F811
    with pair.on(copy):
        assert Correspondence.objects.count() == 1
        return set(request_hint_api.marks(Proceeding.objects.get())[0])


def test_the_same_message_dismissed_on_both_copies_is_one_row_and_stops_nothing(pair, label):  # noqa: F811
    answer(pair, pair.hub, label)
    answer(pair, pair.desk, label)
    settle(pair)
    assert rows(pair, pair.hub) == rows(pair, pair.desk) and list(rows(pair, pair.hub).values()) == [True]
    assert pending(pair) == []


@pytest.mark.parametrize("first, second", [("hub", "desk"), ("desk", "hub")])
def test_a_dismissal_and_its_undo_reach_the_other_copy(pair, label, first, second):  # noqa: F811
    here, there = getattr(pair, first), getattr(pair, second)
    for dismissed in (True, False, True):
        answer(pair, here, label, dismissed)
        settle(pair)
        assert rows(pair, there) == rows(pair, here) and list(rows(pair, there).values()) == [dismissed]
        assert hinted(pair, there) == (set() if dismissed else {label})
    # The other copy can take it back too.
    answer(pair, there, label, False)
    settle(pair)
    assert hinted(pair, here) == {label} and pending(pair) == []


def test_an_older_copy_that_does_not_know_the_table_is_asked_to_update():
    change = {"model": NAME, "op": "I", "fields": {"dismissed": True}}
    older = {c for c in hooks.capabilities() if c != HINTS_CAPABILITY}
    assert not hooks.supports_batch([change], older)
    assert hooks.supports_batch([change], set(hooks.capabilities()))
    assert hooks.supports_batch([{"model": "register.CorrespondenceEntry", "op": "I", "fields": {}}], older)


def test_the_registry_matches_twins_by_case_and_message():
    assert registry.NATURAL_KEYS[NAME] == ("proceeding", "evidence_item")
    assert registry.PULL_ONLY_NATURAL_KEYS[NAME] is None
