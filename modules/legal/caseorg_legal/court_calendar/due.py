"""Where a date to do something by comes from. A person says so; nothing here counts days.

One list of answers and one set of checks for the terms of orders and the dates in the court calendar.
"""

from __future__ import annotations

from datetime import date

from django.db import models


class Basis(models.TextChoices):
    COURT = "court", "Written in the order"
    DOCUMENT = "document", "Written in a document"
    AGREED = "agreed", "Agreed between the parties"
    WORKED_OUT = "worked_out", "Worked out by a person"
    NONE = "none", "No date is given"


def check(basis: str, *, due: date | None, counted_from: date | None, note: str, allowed=Basis.values) -> None:
    """ValueError says what is missing. An empty basis means that nobody has said, which older records may keep."""
    if not basis:
        if counted_from or note:
            raise ValueError("Say where the date comes from.")
        return
    if basis not in allowed:
        raise ValueError("Choose where the date comes from.")
    if basis == Basis.NONE:
        if due:
            raise ValueError("There is a date, so say where it comes from.")
    elif due is None:
        raise ValueError("Give the date.")
    if basis == Basis.WORKED_OUT:
        if counted_from is None:
            raise ValueError("Give the day the date was counted from.")
        if not note:
            raise ValueError("Say how the date was worked out.")
    elif counted_from or note:
        raise ValueError("Only a date someone worked out has a starting day and working.")
