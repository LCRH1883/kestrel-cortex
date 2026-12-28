"""Statement answers given on a server and a paired desktop while apart. Two real databases; made-up mail."""

import uuid
from datetime import UTC, datetime

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event, EventAccount, EventLink
from caseorg_core.chronology.services import View
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.people.test_note_sync import pair, pending, settle  # noqa: F401  (pair is a fixture)
from caseorg_legal.register.test_request_hint_api import mail

from .models import StatementComparison, StatementPairAnswer
from .services import statement_answers


@pytest.fixture
def both(pair):  # noqa: F811
    """A group of two statements that both copies hold."""
    with pair.on(pair.hub):
        user, case = pair.hub.user, Proceeding.objects.get()
        event = Event.objects.create(description="Work stopped", precision="unknown", created_by=user)
        EventLink.objects.create(event=event, proceeding=case)
        accounts = []
        for n, words in ((1, "It stopped on 12 May."), (2, "It stopped on 13 May.")):
            label = mail(user, body=words, n=n, code="WHY")
            anchor = Anchor.objects.create(version=DocumentVersion.objects.get(evidence_item__label=label),
                                           kind="pages", page_start=1, page_end=1, quote=words, created_by=user)
            accounts.append(EventAccount.objects.create(event=event, anchor=anchor, created_by=user,
                                                        precision="unknown", source_text=words))
        group = StatementComparison.objects.create(proceeding=case, title="Which day", account_count=2, created_by=user)
        group.accounts.set(accounts)
    settle(pair)
    return pair


def say(pair, copy, answer, reason="", turned=False):  # noqa: F811
    with pair.on(copy):
        group = StatementComparison.objects.get()
        first, second = group.accounts.order_by("source_text")[::-1 if turned else 1]
        statement_answers.save(group, View(group.proceeding), copy.user, first=first.pk, second=second.pk, answer=answer,
                               reason=reason, quote_hashes=[statement_answers.fingerprint(a.anchor.quote)
                                                            for a in (first, second)])


def answers(pair, copy):  # noqa: F811
    """Newest first, as the screen gives them: (sync id, words of the first statement, answer, reason, changed)."""
    with pair.on(copy):
        group = StatementComparison.objects.get()
        members = statement_answers.available_members(group, View(group.proceeding), copy.user)
        words = {a.pk: a.source_text for a in members}
        ids = {r.pk: str(uuid_for(r)) for r in StatementPairAnswer.objects.all()}
        return [(ids[r["id"]], words[r["first"]], r["answer"], r["reason"], r["changed"])
                for r in statement_answers.answers(group, members)]


@pytest.mark.parametrize("turned", [False, True])
def test_the_same_answer_given_on_both_copies_stops_nothing(both, turned):
    say(both, both.hub, "conflicts", "Two days")
    say(both, both.desk, "conflicts", "Two days", turned=turned)
    settle(both)
    assert pending(both) == []
    here, there = answers(both, both.hub), answers(both, both.desk)
    assert here == there and [row[2:] for row in here] == [("conflicts", "Two days", False)] * 2
    assert (here[0][1] != here[1][1]) == turned


def test_different_answers_are_both_kept_and_the_newest_counts_everywhere(both):
    say(both, both.desk, "agrees")
    say(both, both.hub, "conflicts")
    settle(both)
    assert [row[2] for row in answers(both, both.hub)] == ["conflicts", "agrees"]
    # Changing one's mind back to an earlier answer is a new answer, not an edit of the old one.
    say(both, both.desk, "agrees")
    settle(both)
    assert answers(both, both.hub) == answers(both, both.desk)
    assert [row[2] for row in answers(both, both.hub)] == ["agrees", "conflicts", "agrees"]
    assert pending(both) == []


def test_two_answers_of_the_same_time_are_in_the_same_order_on_both_copies(both):
    at = datetime(2026, 1, 5, 12, tzinfo=UTC)
    # The first answer saved gets the highest key, so neither the row number nor the order of arrival can decide.
    for copy, answer, key in ((both.hub, "agrees", 9), (both.hub, "not_settled", 5), (both.desk, "conflicts", 7)):
        say(both, copy, answer)
        with both.on(copy):
            StatementPairAnswer.objects.filter(answer=answer).update(created_at=at, key=uuid.UUID(int=key))
    settle(both)
    assert answers(both, both.hub) == answers(both, both.desk)
    assert [row[2] for row in answers(both, both.desk)] == ["agrees", "conflicts", "not_settled"]


@pytest.mark.parametrize("gone", ["group", "account"])
def test_deleting_a_group_or_a_statement_takes_its_answers_on_both_copies(both, gone):
    say(both, both.hub, "agrees")
    say(both, both.desk, "conflicts")
    settle(both)
    with both.on(both.hub):
        (StatementComparison.objects.get() if gone == "group" else EventAccount.objects.first()).delete()
    settle(both)
    for copy in both.both:
        with both.on(copy):
            assert not StatementPairAnswer.objects.exists()
            assert StatementComparison.objects.exists() == (gone == "account")
    assert pending(both) == []
