"""Why a person matters in a case: read it, and save it without losing words written meanwhile elsewhere."""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.merge_models import active_merges, with_merged

from .models import CasePersonNote

CHANGED = "This text was changed meanwhile, so nothing was saved. Your words are still here."
TOO_LONG = f"At most {CasePersonNote.WHY_MAX:,} characters."


class NoteError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def person_of_case(proceeding, party_id: int) -> int | None:
    """The record kept for this person, or None when they are not a person of the case."""
    merges = dict(active_merges().values_list("merged_id", "kept_id"))
    kept = name_rejections.resolve(party_id, merges)
    members = {name_rejections.resolve(pk, merges) for pk in case_people.party_ids(proceeding)}
    return kept if kept in members else None


def merged_into(person: int) -> list[int]:
    return sorted(with_merged([person]) - {person})


def payload(proceeding, person: int) -> dict:
    notes = {n.party_id: n for n in CasePersonNote.objects.filter(
        proceeding=proceeding, party_id__in=[person, *merged_into(person)]).select_related("party").order_by("id")}
    own = notes.pop(person, None)
    return {
        "text": own.why if own else "",
        "updated_at": own.updated_at if own else None,
        "from_merged": [{"id": n.id, "name": n.party.name, "text": n.why} for n in notes.values()
                        if n.why and n.added_at is None],
    }


@transaction.atomic
def save(*, proceeding, person: int, why: str, was: str, user, added: int | None = None) -> None:
    """``was`` is the text the person started from. ``added``: a merged record's text that ``why`` now includes."""
    why = why.replace("\r\n", "\n").strip()
    if len(why) > CasePersonNote.WHY_MAX:
        raise NoteError(TOO_LONG)
    note = CasePersonNote.objects.select_for_update().filter(proceeding=proceeding, party_id=person).first()
    if (note.why if note else "") != was:
        raise NoteError(CHANGED, 409)
    if note is None:
        try:
            with transaction.atomic():
                CasePersonNote.objects.create(proceeding=proceeding, party_id=person, why=why, updated_by=user)
        except IntegrityError:
            raise NoteError(CHANGED, 409) from None
    elif note.why != why:
        note.why, note.updated_by = why, user
        note.save(update_fields=["why", "updated_by", "updated_at"])
    if added is not None:
        merged = CasePersonNote.objects.filter(pk=added, proceeding=proceeding, party_id__in=merged_into(person)).first()
        if merged is None:
            raise NoteError(CHANGED, 409)
        merged.added_at = timezone.now()
        merged.save(update_fields=["added_at", "updated_at"])
