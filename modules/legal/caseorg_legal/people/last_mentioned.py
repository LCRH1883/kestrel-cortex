"""The latest date a person comes up: the date on the thing itself, never when it was uploaded or edited.

An event counts by when it happened, a message by when it was sent, a file by the date it bears and testimony by the
day it was given. Dates after today are ignored and an undated record gives no date. A date known only to the month
or year stays that way ("2024-04", "April 2024"): no day is made up for it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from caseorg_core.chronology.models import Precision, RangeMeaning, format_date

# On the same day, the first of these is shown. An exact day comes before a month or year stored as its first day.
KINDS = ("event", "testimony", "document", "letter", "email", "chat")
SHOWN = {Precision.DAY: 10, Precision.MONTH: 7, Precision.YEAR: 4}  # how much of YYYY-MM-DD is known


@dataclass(frozen=True)
class Found:
    day: date
    precision: str
    kind: str
    ref: int
    url: str
    label: str

    @property
    def order(self) -> tuple:
        return (self.day, self.precision == Precision.DAY, -KINDS.index(self.kind), self.ref)


class Latest:
    """Keeps the latest dated record of each person."""

    def __init__(self, today: date):
        self.today = today
        self._found: dict[int, Found] = {}

    def offer(self, people, day: date | None, kind: str, ref: int, url: str, *, precision=Precision.DAY,
              label: str = "") -> None:
        if day is None or day > self.today or precision not in SHOWN:
            return
        found = Found(day, precision, kind, ref, url, label)
        for person in people:
            known = self._found.get(person)
            if known is None or found.order > known.order:
                self._found[person] = found

    def offer_event(self, people, event, url: str) -> None:
        """A stretch of time counts by its end once that has passed; "at some point between" only by its start."""
        start, end = event.date_start, event.date_end
        lasted = end and end <= self.today and event.range_meaning == RangeMeaning.LASTED
        event.time = None  # the list shows the day; the event itself has the time (this copy is never saved)
        self.offer(people, end if lasted else start, "event", event.pk, url, precision=event.precision,
                   label=event.date_label)

    def payload(self, person: int) -> dict | None:
        found = self._found.get(person)
        if found is None:
            return None
        return {"date": found.day.isoformat()[:SHOWN[found.precision]], "precision": str(found.precision),
                "label": found.label or format_date(found.day, found.precision), "kind": found.kind,
                "url": found.url}
