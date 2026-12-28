"""Do two statements of a comparison group agree? A person answers, and every answer is kept.

An answer is only ever added; the newest one for a pair is the one that counts. The two statements are looked up in
both directions, because their row numbers differ between computers. Each answer keeps a fingerprint of the two quotes
it was given on, so a quote that changed since asks for a new look instead of keeping an old answer standing."""

import hashlib

from django.db import transaction

from ..models import StatementComparison, StatementPairAnswer
from .common import AnalysisError
from .comparisons import exact_accounts, permitted

UNAVAILABLE = "A statement in this group is no longer available."
QUOTE_CHANGED = "A quote changed. Look again."


def quote_of(account) -> str:
    return (account.evidence_use.anchor if account.evidence_use else account.anchor).quote


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def available_members(group, view, user) -> list | None:
    """The group's statements in order, or None when any one of them may not be read: then nothing of it is shown."""
    members = [a for a in exact_accounts(group.proceeding).filter(pk__in=group.accounts.values("pk"))
               if permitted(a, view, user)]
    return members if len(members) == group.account_count else None


def answers(group, members) -> list[dict]:
    """Every answer given in the group, newest first. ``changed``: a quote is not the one it was given on."""
    now = {a.pk: fingerprint(quote_of(a)) for a in members}
    given = group.answers.filter(first__in=now, second__in=now).select_related("created_by")
    return [{
        "id": row.pk, "first": row.first_id, "second": row.second_id, "answer": row.answer, "reason": row.reason,
        "by": row.created_by.get_full_name() or row.created_by.get_username(), "at": row.created_at,
        "changed": (now[row.first_id], now[row.second_id]) != (row.first_quote, row.second_quote),
    } for row in given]


def save(group, view, user, *, first: int, second: int, answer: str, reason: str, quote_hashes: list[str]):
    with transaction.atomic():
        group = StatementComparison.objects.select_for_update().get(pk=group.pk)
        members = available_members(group, view, user)
        if members is None:
            raise AnalysisError(UNAVAILABLE, 409, "unavailable")
        by_id = {a.pk: a for a in members}
        if first == second or first not in by_id or second not in by_id:
            raise AnalysisError("Choose two different statements of this group.", 400, "invalid")
        now = [fingerprint(quote_of(by_id[pk])) for pk in (first, second)]
        if now != quote_hashes:
            raise AnalysisError(QUOTE_CHANGED, 409, "quote_changed")
        return StatementPairAnswer.objects.create(
            comparison=group, first=by_id[first], second=by_id[second], answer=answer, reason=reason.strip(),
            first_quote=now[0], second_quote=now[1], created_by=user)
