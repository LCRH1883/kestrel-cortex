"""Names a reviewer has ruled out for a person in one case, and the dictionary a mention scan uses.

``reject`` records that a name the scan offers for a person (an alias such as "Kim") is never to be matched to them
in this case;
``withdraw``/``withdraw_pair`` allow it again. Both are explicit reviewer actions: they never create, change or
merge a person, an identifier or a case role, and each writes one activity entry with ids only (never the name).
The change is rolled back if that entry cannot be written.

``dictionary(proceeding)`` is what a scan matches against: the case's approved names
(``case_people.approved_name_terms``) without the rejected (person, name) pairs, read fresh on every call so a
retry or a new scan never offers a rejected name again. A rejection made against a record later merged into
another applies to the kept record while the merge stands.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.ai.services.mention_candidates import NameTerm, name_index

from . import case_people
from .merge_models import active_merges
from .models import NameRejection, NameRejectionWithdrawal, Proceeding
from .name_forms import folded


class RejectionError(ValueError):
    pass


class ActivityLogUnavailable(RuntimeError):
    """The activity entry could not be written, so nothing was saved."""


@dataclass(frozen=True)
class Dictionary:
    terms: tuple[NameTerm, ...]
    rejected: frozenset[tuple[int, str]]  # (person id, name as matched)
    index: dict[str, tuple[int, ...]]  # name as matched -> people it may be
    digest: str  # changes whenever a name or rejection changes the index; holds no names


def _merges() -> dict[int, int]:
    return dict(active_merges().values_list("merged_id", "kept_id"))


def resolve(party_id: int, merges: dict[int, int]) -> int:
    """The record a person now lives on, following merges (merge chains end; a cycle stops at the start)."""
    seen = {party_id}
    while party_id in merges and merges[party_id] not in seen:
        party_id = merges[party_id]
        seen.add(party_id)
    return party_id


def active(proceeding: Proceeding):
    return NameRejection.objects.filter(proceeding=proceeding, withdrawals__isnull=True)


def active_pairs(proceeding: Proceeding, merges: dict[int, int] | None = None) -> frozenset[tuple[int, str]]:
    merges = _merges() if merges is None else merges
    return frozenset((resolve(pid, merges), term) for pid, term in active(proceeding).values_list("party_id", "term"))


def _terms(proceeding: Proceeding, merges: dict[int, int]) -> tuple[NameTerm, ...]:
    """Names of a record merged into another count as the kept person's, so no candidate is a merged record."""
    found = {NameTerm(resolve(pid, merges), value) for pid, value in case_people.approved_name_terms(proceeding)}
    return tuple(sorted(found, key=lambda t: (t.party_id, t.value)))


def dictionary(proceeding: Proceeding) -> Dictionary:
    merges = _merges()
    terms = _terms(proceeding, merges)
    rejected = active_pairs(proceeding, merges)
    index = name_index(terms, rejected_terms=rejected)  # stored terms are used as matched, never compared again
    digest = hashlib.sha256(json.dumps(sorted(index.items()), ensure_ascii=False).encode()).hexdigest()
    return Dictionary(terms, rejected, index, digest)


def frozen_index(proceeding: Proceeding, terms) -> dict[str, tuple[int, ...]]:
    """The matcher index for names a scan froze when it started, under today's merges and rejections.

    ``terms`` holds (person id, name as recorded) pairs from ``dictionary(...).terms``. Re-reading the rejections for
    every batch lets a name ruled out mid-scan, or before a retry, apply to the text that is still to be read.
    """
    merges = _merges()
    current = {NameTerm(resolve(int(pid), merges), str(value)) for pid, value in terms}
    return name_index(current, rejected_terms=active_pairs(proceeding, merges))


def _who(user) -> tuple:
    if user is not None and getattr(user, "is_authenticated", False):
        return user, user.get_username()[:150]
    return None, ""


def _log(user, action: str, proceeding: Proceeding, rejection: NameRejection, **detail) -> None:
    event = audit.record(user, action, proceeding=proceeding, target=("name rejection", str(rejection.pk), ""),
                         detail={"person": rejection.party_id, **detail})
    if event is None:
        raise ActivityLogUnavailable("Could not record this in the activity log. Nothing was saved.")


def _offered(proceeding: Proceeding, party_id: int, value: str) -> tuple[int, str]:
    """(person, term) for a name the scan offers for this person here now, whether or not it is rejected.

    ``value`` is the name as matched (a mention's term or its written text): its folded form is the dictionary key.
    """
    term = folded(value)
    merges = _merges()
    party_id = resolve(party_id, merges)
    if party_id not in name_index(_terms(proceeding, merges)).get(term, ()):
        raise RejectionError("This name isn't recorded for this person in this case.")
    if len(term) > NameRejection._meta.get_field("term").max_length:
        raise RejectionError("This name is too long.")
    return party_id, term


def _lock(proceeding: Proceeding) -> None:
    # Two reviewers deciding the same pair at once must not both add a rejection.
    list(Proceeding.objects.select_for_update().filter(pk=proceeding.pk).values_list("pk", flat=True))


@transaction.atomic
def reject(*, proceeding: Proceeding, party_id: int, value: str, origin: str = NameRejection.Origin.DOCUMENT,
           user=None) -> NameRejection:
    """Never match ``value`` to this person in this case again. Rejecting a rejected pair changes nothing."""
    if origin not in NameRejection.Origin.values:
        raise RejectionError("Unknown origin.")
    party_id, term = _offered(proceeding, party_id, value)
    _lock(proceeding)
    merges = _merges()
    for rejection in active(proceeding).filter(term=term).order_by("id"):
        if resolve(rejection.party_id, merges) == party_id:
            return rejection
    who, name = _who(user)
    rejection = NameRejection.objects.create(proceeding=proceeding, party_id=party_id, term=term, origin=origin,
                                             created_by=who, reviewer=name)
    _log(user, actions.NAME_REJECTED, proceeding, rejection, origin=origin)
    return rejection


@transaction.atomic
def withdraw(*, rejection: NameRejection, user=None) -> NameRejectionWithdrawal:
    """Allow one rejection's name again. Withdrawing a withdrawn rejection changes nothing."""
    _lock(rejection.proceeding)
    existing = rejection.withdrawals.order_by("id").first()
    if existing:
        return existing
    who, name = _who(user)
    withdrawal = NameRejectionWithdrawal.objects.create(rejection=rejection, created_by=who, reviewer=name)
    _log(user, actions.NAME_REJECTION_WITHDRAWN, rejection.proceeding, rejection)
    return withdrawal


@transaction.atomic
def withdraw_pair(*, proceeding: Proceeding, party_id: int, value: str, user=None) -> int:
    """Allow a name for a person again: withdraws every active rejection of the pair here, and returns how many.

    A rejection of the same pair that arrives later from another copy stays in force until it is withdrawn too. The
    person need not still have the name or be in the case: an allowed name that matches nobody changes nothing.
    """
    term = folded(value)
    _lock(proceeding)
    merges = _merges()
    party_id = resolve(party_id, merges)
    rows = [r for r in active(proceeding).filter(term=term).order_by("id") if resolve(r.party_id, merges) == party_id]
    for rejection in rows:
        withdraw(rejection=rejection, user=user)
    return len(rows)
