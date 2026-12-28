"""Reply dates: a deadline in the court calendar that names the document to reply to, who must, and its source.

Nothing here counts days. A person enters the date, or accepts one an AI found, and says where it comes from. A date
someone worked out needs both the rule and the day it was counted from, and stays Tentative. If the recorded step it was
counted from changes later, the date is left as it is and marked for checking.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from functools import cached_property

from django.db.models import Q

from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.cases.roles import kept_roles, shown
from caseorg_core.documents import scope
from caseorg_legal.register.models import DocumentFamily, ProceduralEvent
from caseorg_legal.register.visibility import visible_family_versions

from . import due
from .models import CourtDate

CAPABILITY = "court-reply-dates-v1"
FIELDS = ("reply_to", "reply_party", "basis", "basis_note", "counted_from", "counted_event")
BASES = (due.Basis.COURT, due.Basis.DOCUMENT, due.Basis.AGREED, due.Basis.WORKED_OUT)
OPEN = (CourtDate.Status.SCHEDULED, CourtDate.Status.TENTATIVE)
_COUNTED = re.compile(r"^(\d{1,4}) calendar days after (\d{4}-\d{2}-\d{2})$")


def has_reply(change: dict) -> bool:
    """A copy without the columns would accept the date, drop its source, and later send the empty source back."""
    fields = change.get("fields") or {}
    return change.get("model") == "court_calendar.CourtDate" and any(fields.get(name) for name in FIELDS)


def with_reply(rows):
    """Load what ``Shown.payload`` reads, so that a list takes the same number of queries at any length."""
    return rows.select_related(
        "proceeding", "reply_to", "reply_party__party", "counted_event", "created_by"
    ).prefetch_related("counted_event__recipients")


def _visible_families(proceeding: Proceeding):
    """Documents this case may see: one with no file yet, or with at least one version it may open."""
    return DocumentFamily.objects.filter(proceeding=proceeding).filter(
        Q(versions__isnull=True) | Q(id__in=visible_family_versions(proceeding).values("family_id"))
    ).distinct()


def _visible_events(proceeding: Proceeding):
    return ProceduralEvent.objects.filter(proceeding=proceeding).filter(
        Q(family_version__isnull=True) | Q(family_version__in=visible_family_versions(proceeding))
    ).filter(Q(family__isnull=True) | Q(family__in=_visible_families(proceeding)))


def title_for(party: ProceedingParty | None) -> str:
    """The date's name. It goes to outside calendars, so it never names the document."""
    return f"Reply due from {party.party.display_name}"[:240] if party else "Reply due"


class Shown:
    """The reply part of a case's court dates, leaving out every document, step and letter the case may not see."""

    def __init__(self, proceeding: Proceeding, dates: list[CourtDate]):
        self.proceeding, self.dates = proceeding, dates

    @cached_property
    def _kept(self) -> dict[int, ProceedingParty]:
        return kept_roles(d.reply_party for d in self.dates)

    def title(self, cd: CourtDate) -> str:
        """The date's title. One the app made for a merged person's own role has the name of the person kept."""
        kept = self._kept.get(cd.reply_party_id)
        return title_for(kept) if kept and cd.title == title_for(cd.reply_party) else cd.title

    @cached_property
    def _families(self) -> set[int]:
        ids = {d.reply_to_id for d in self.dates} - {None}
        return set(_visible_families(self.proceeding).filter(id__in=ids).values_list("id", flat=True)) if ids else set()

    @cached_property
    def _events(self) -> set[int]:
        ids = {d.counted_event_id for d in self.dates} - {None}
        return set(_visible_events(self.proceeding).filter(id__in=ids).values_list("id", flat=True)) if ids else set()

    @cached_property
    def _labels(self) -> set[str]:
        labels = {d.source_label for d in self.dates} - {""}
        if not labels:
            return set()
        items = scope.visible_items(self.proceeding).filter(
            Q(label__in=labels) | Q(label_aliases__label__in=labels)
        ).values_list("label", "label_aliases__label")
        return {label for pair in items for label in pair if label}

    def document(self, cd: CourtDate) -> dict | None:
        return {"id": cd.reply_to_id, "label": cd.reply_to.display_label} if cd.reply_to_id in self._families else None

    def payload(self, cd: CourtDate) -> dict:
        hidden = cd.reply_to_id is not None and cd.reply_to_id not in self._families
        event = cd.counted_event if cd.counted_event_id in self._events and not hidden else None
        party = self._kept.get(cd.reply_party_id, cd.reply_party)
        return {
            "source_label": cd.source_label if cd.source_label in self._labels else "",
            "reply_to": self.document(cd),
            "reply_party": {"id": party.id, "name": party.party.display_name, "side": party.side} if party else None,
            "basis": cd.basis,
            # Free words about a document or letter this case may not see could describe it.
            "basis_note": "" if hidden or cd.source_label not in {"", *self._labels} else cd.basis_note,
            "counted_from": cd.counted_from.isoformat() if cd.counted_from else None,
            "counted_event": {"id": event.id, "label": event.get_event_kind_display()} if event else None,
            "counted_changed": event is not None and cd.counted_from not in _days(event),
            "created_by": cd.created_by.get_full_name() or cd.created_by.get_username(),
        }


def _days(event: ProceduralEvent) -> set[date | None]:
    return {event.event_date, *(r.served_on for r in event.recipients.all())} - {None}


def _one(rows, raw, words: str):
    if raw in (None, ""):
        return None
    row = rows.filter(id=raw).first()
    if row is None:
        raise ValueError(words)
    return row


def apply(cd: CourtDate, data: dict, due_on: date) -> None:
    """Set the reply fields that were sent and check them together. ValueError says what is wrong, in words.

    The document, party and step are looked up only when sent: a link this case may no longer see is kept, not judged.
    """
    proceeding = cd.proceeding
    titled, was = {title_for(cd.reply_party), title_for(shown(cd.reply_party))}, cd.basis
    if "reply_to" in data:
        cd.reply_to = _one(_visible_families(proceeding), data["reply_to"], "Choose a document of this case.")
    if "reply_party" in data:
        cd.reply_party = _one(
            ProceedingParty.objects.filter(proceeding=proceeding).select_related("party"), data["reply_party"],
            "Choose a party of this case.",
        )
    if "counted_event" in data:
        cd.counted_event = _one(_visible_events(proceeding), data["counted_event"], "Choose a step of this case.")
    for field in ("basis", "basis_note"):
        if field in data:
            setattr(cd, field, (data[field] or "").strip())
    if "counted_from" in data:
        cd.counted_from = data["counted_from"]

    if cd.reply_to_id and cd.kind != CourtDate.Kind.DEADLINE:
        raise ValueError("A reply date is a deadline. Remove the document to use another type.")
    if cd.reply_party_id and not cd.reply_to_id and "reply_party" in data and "reply_to" in data:
        raise ValueError("Choose the document to reply to.")
    worked_out = cd.basis == due.Basis.WORKED_OUT
    if not worked_out and (cd.counted_event_id or cd.counted_from):
        if any(data.get(f) for f in ("counted_from", "counted_event")):
            raise ValueError("Only a date someone worked out has a starting day.")
        cd.counted_from = cd.counted_event = None  # the source was changed: the old working no longer applies
    # A note is asked for with a worked-out date, and welcome with the others (the order, page or letter).
    # A date with no source keeps words it already has: an AI's working that the app could not read (from_ai).
    checked = worked_out or (not cd.basis and "basis_note" in data)
    due.check(
        cd.basis, due=due_on, counted_from=cd.counted_from, note=cd.basis_note if checked else "", allowed=BASES,
    )
    if cd.status in OPEN:
        if worked_out:
            cd.status = CourtDate.Status.TENTATIVE
        elif was == due.Basis.WORKED_OUT and "status" not in data:
            cd.status = CourtDate.Status.SCHEDULED
    if cd.reply_to_id and (not cd.title or cd.title in titled):
        cd.title = title_for(cd.reply_party)


def from_ai(day: date, worked_out: str) -> dict:
    """The source of a date an AI found in a letter and a person accepted.

    Working that cannot be read as a count from a day is kept in words, with no source: nobody has said it is right.
    """
    if not worked_out:
        return {"basis": due.Basis.DOCUMENT}
    in_words = {"basis_note": f"Worked out by AI: {worked_out}"[:300]}
    match = _COUNTED.match(worked_out)
    if match is None:
        return in_words
    try:
        start = date.fromisoformat(match[2])
    except ValueError:
        return in_words
    if start + timedelta(days=int(match[1])) != day:
        return in_words
    return {"basis": due.Basis.WORKED_OUT, "basis_note": worked_out, "counted_from": start}
