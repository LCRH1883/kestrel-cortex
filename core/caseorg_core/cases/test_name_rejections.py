"""Names ruled out for a person in one case, and the dictionary a mention scan uses (M3; invented names only)."""

import pytest
from django.contrib.auth import get_user_model
from django.forms.models import model_to_dict

from caseorg_core.ai.services.mention_candidates import scan
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases import merge as merging
from caseorg_core.cases import name_rejections as rejections
from caseorg_core.cases import trash
from caseorg_core.cases.models import (NameRejection, NameRejectionWithdrawal, Party, PartyIdentifier, PartyMerge,
                                       Proceeding, ProceedingParty)
from caseorg_core.sync import hooks, registry

pytestmark = pytest.mark.django_db
TEXT = "Ask Kim and Alex Kim before Jordan Kim replies."


def case(code):
    return Proceeding.objects.create(label=f"Synthetic {code}", code=code, is_synthetic=True)


def witness(proceeding, name, short=""):
    party = Party.objects.create(name=name, kind=Party.Kind.PERSON, short_name=short)
    ProceedingParty.objects.create(proceeding=proceeding, party=party, role=ProceedingParty.Role.WITNESS)
    return party


@pytest.fixture
def kims():
    here = case("NR1")
    return here, witness(here, "Alex Kim", short="Kim"), witness(here, "Jordan Kim", short="Kim")


@pytest.fixture
def reviewer():
    return get_user_model().objects.create_user("reviewer", password="a-long-test-password")


def names(proceeding, text=TEXT):
    return [(m.written, m.candidates) for m in scan(text, rejections.dictionary(proceeding).index).mentions
            if m.kind == "name"]


def test_people_sharing_a_surname_stay_distinct(kims):
    here, alex, jordan = kims
    assert rejections.dictionary(here).index["kim"] == (alex.id, jordan.id)
    assert names(here) == [("Kim", (alex.id, jordan.id)), ("Alex Kim", (alex.id,)), ("Jordan Kim", (jordan.id,))]


def test_rejection_persists_whenever_the_dictionary_is_rebuilt(kims, reviewer):
    here, alex, jordan = kims
    before = rejections.dictionary(here).digest
    rejection = rejections.reject(proceeding=here, party_id=jordan.id, value="  KIM ", user=reviewer)
    assert rejection.term == "kim" and rejection.reviewer == "reviewer" and rejection.origin == "document"
    for _ in range(2):  # a retry, then a new scan: both read the rejection again
        built = rejections.dictionary(here)
        assert built.index["kim"] == (alex.id,) and (jordan.id, "kim") in built.rejected
        assert names(here)[0] == ("Kim", (alex.id,))
    assert built.digest != before
    assert ("Jordan Kim", (jordan.id,)) in names(here)  # only that name is ruled out, not the person
    assert rejections.withdraw_pair(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer) == 1
    assert rejections.dictionary(here).digest == before


def test_rejecting_twice_keeps_one_row_and_logs_ids_only(kims, reviewer):
    here, _, jordan = kims
    first = rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    assert rejections.reject(proceeding=here, party_id=jordan.id, value="kim", user=reviewer) == first
    assert NameRejection.objects.count() == 1
    event = AuditEvent.objects.get(action="people.name_rejected")
    assert event.detail == {"person": jordan.id, "origin": "document"} and event.target_id == str(first.pk)
    assert "kim" not in (event.target_label + str(event.detail)).casefold()


def test_only_a_name_offered_for_that_person_here_can_be_rejected(kims, reviewer):
    here, alex, _ = kims
    PartyIdentifier.objects.create(party=alex, kind="alias", value="Mr. Kim")  # offered as "kim", not "mr. kim"
    stranger = witness(case("NR2"), "Robin Park")
    for party_id, value in [(alex.id, "Al"), (alex.id, "Mr. Kim"), (alex.id, "Jordan Kim"), (stranger.id, "Robin Park"),
                            (alex.id, "K" * 301)]:
        with pytest.raises(rejections.RejectionError, match="isn't recorded for this person"):
            rejections.reject(proceeding=here, party_id=party_id, value=value, user=reviewer)
    assert not NameRejection.objects.exists() and not AuditEvent.objects.filter(action__startswith="people.").exists()


def test_stacked_titles_and_honorifics_reject_exactly_the_offered_name(kims, reviewer):
    here, alex, jordan = kims
    PartyIdentifier.objects.create(party=alex, kind="alias", value="박서연선배님")  # offered as 박서연선배
    PartyIdentifier.objects.create(party=alex, kind="alias", value="Mr Dr Kim")  # offered as "dr kim"
    PartyIdentifier.objects.create(party=jordan, kind="alias", value="박서연")
    rejections.reject(proceeding=here, party_id=alex.id, value="박서연선배", user=reviewer)
    rejections.reject(proceeding=here, party_id=alex.id, value="DR  Kim", user=reviewer)
    index = rejections.dictionary(here).index
    assert "박서연선배" not in index and "dr kim" not in index
    assert index["박서연"] == (jordan.id,) and index["kim"] == (alex.id, jordan.id)
    assert set(NameRejection.objects.values_list("term", flat=True)) == {"박서연선배", "dr kim"}


def test_a_rejection_belongs_to_one_case(kims, reviewer):
    here, alex, jordan = kims
    there = case("NR3")
    ProceedingParty.objects.create(proceeding=there, party=jordan, role=ProceedingParty.Role.WITNESS)
    ProceedingParty.objects.create(proceeding=there, party=alex, role=ProceedingParty.Role.WITNESS)
    rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    assert rejections.dictionary(there).index["kim"] == (alex.id, jordan.id)


def test_withdrawing_appends_and_rejecting_again_adds_a_row(kims, reviewer):
    here, _, jordan = kims
    rejection = rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    saved = model_to_dict(rejection)
    withdrawal = rejections.withdraw(rejection=rejection, user=reviewer)
    assert rejections.withdraw(rejection=rejection, user=reviewer) == withdrawal
    rejection.refresh_from_db()
    assert model_to_dict(rejection) == saved and not rejections.active_pairs(here)
    again = rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    assert again.pk != rejection.pk and rejections.active_pairs(here) == {(jordan.id, "kim")}
    assert list(AuditEvent.objects.order_by("id").values_list("action", flat=True)) == [
        "people.name_rejected", "people.name_rejection_withdrawn", "people.name_rejected"]


def test_a_rejection_from_another_copy_stays_until_withdrawn_too(kims, reviewer):
    here, _, jordan = kims
    first = rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    NameRejection.objects.create(proceeding=here, party=jordan, term="kim")  # arrived by sync from another copy
    rejections.withdraw(rejection=first, user=reviewer)
    assert rejections.active_pairs(here) == {(jordan.id, "kim")}
    assert rejections.withdraw_pair(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer) == 1
    assert not rejections.active_pairs(here) and NameRejectionWithdrawal.objects.count() == 2


def test_a_merge_applies_the_rejection_to_the_kept_person_until_undone(kims, reviewer):
    here, alex, jordan = kims
    duplicate = witness(here, "J. Kim", short="Kim")
    rejections.reject(proceeding=here, party_id=duplicate.id, value="Kim", user=reviewer)
    result = merging.merge(merged=duplicate, kept=jordan, user=reviewer)
    assert NameRejection.objects.get().party_id == duplicate.id  # never edited, so merge leaves it
    assert ["cases.NameRejection"] == [r["model"] for r in result["left"] if r["model"] == "cases.NameRejection"]
    assert rejections.active_pairs(here) == {(jordan.id, "kim")}
    assert rejections.dictionary(here).index["kim"] == (alex.id,)
    # Rejecting the kept person again finds the rejection made against the merged record.
    assert rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer).party_id == duplicate.id
    merging.undo(record=PartyMerge.objects.get(kind=PartyMerge.Kind.MERGE), user=reviewer)
    assert rejections.active_pairs(here) == {(duplicate.id, "kim")}


def test_rejecting_never_writes_people_or_roles(kims, reviewer):
    here, alex, jordan = kims
    models = (Party, PartyIdentifier, ProceedingParty, PartyMerge)
    before = [m.objects.count() for m in models]
    rejection = rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    rejections.withdraw(rejection=rejection, user=reviewer)
    assert [m.objects.count() for m in models] == before


def test_active_pairs_takes_two_queries(kims, reviewer, django_assert_num_queries):
    here, alex, jordan = kims
    rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    with django_assert_num_queries(2):
        rejections.active_pairs(here)
    for i in range(20):
        NameRejection.objects.create(proceeding=here, party=alex, term=f"name {i}")
    with django_assert_num_queries(2):
        assert len(rejections.active_pairs(here)) == 21


def test_a_failed_activity_entry_saves_nothing(kims, reviewer, monkeypatch):
    here, _, jordan = kims
    monkeypatch.setattr(rejections.audit, "record", lambda *a, **k: None)
    with pytest.raises(rejections.ActivityLogUnavailable):
        rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer)
    assert not NameRejection.objects.exists()


def test_erasing_a_case_removes_its_rejections_and_withdrawals(kims, reviewer):
    here, _, jordan = kims
    rejections.withdraw(rejection=rejections.reject(proceeding=here, party_id=jordan.id, value="Kim", user=reviewer),
                        user=reviewer)
    here = trash.trash(here, user=reviewer)
    trash.erase(here, confirm=here.code, user=reviewer)
    assert not NameRejection.objects.exists() and not NameRejectionWithdrawal.objects.exists()
    assert Party.objects.filter(pk=jordan.pk).exists()  # the person outlives the case


def test_sync_classification_and_older_peers():
    assert registry.REGISTRY["cases.NameRejection"] == registry.IMMUTABLE
    assert registry.REGISTRY["cases.NameRejectionWithdrawal"] == registry.IMMUTABLE
    assert "name-rejections-v1" in hooks.capabilities()
    for model in ("cases.NameRejection", "cases.NameRejectionWithdrawal"):
        assert not hooks.supports_batch([{"model": model}], set())
        assert hooks.supports_batch([{"model": model}], set(hooks.capabilities()))
    assert hooks.supports_batch([{"model": "cases.Party"}], set())
