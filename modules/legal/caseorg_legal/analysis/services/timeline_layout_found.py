"""What the layout reader found in one document, and the helpers its parts share."""

import re
from dataclasses import dataclass, field

from . import timeline_missed, timeline_states
from .timeline_dates import PASSAGE_LIMIT

LABEL = "Source mentions a date"
_NOT_AN_EVENT = ("Source records a denial or condition:", "Source reports a future date:", "Source reports order:")


@dataclass
class Found:
    """Offers and the spans that no other reader should read, by block."""

    offers: dict = field(default_factory=dict)
    claimed: dict = field(default_factory=dict)
    own: dict = field(default_factory=dict)  # starts of offers whose date stands in the same line
    record: bool = False  # the document is a log, a register, a list or a form, not prose

    def claim(self, text, *, weak=False):
        """``weak`` keeps denials, plans and things not done, which the sentence readers offer as something other than an event."""
        self.claimed.setdefault(text.pk, []).append((text.start, text.end, weak))

    def merge(self, pk, sentences):
        """The offers for one block, then what the sentence readers found outside every claimed span.

        A sentence reader that knows a line reports something that did not happen, or not yet, is right about that line.
        """
        spans, offers, own, kept = self.claimed.get(pk, ()), list(self.offers.get(pk, ())), self.own.get(pk, ()), []
        for entry in sentences:
            start, end, _, wording = entry
            state = timeline_missed.split(wording) or timeline_states.kind_of(wording) not in (None, "", "document")
            line = next((offer for offer in offers if offer[0] in own and start <= offer[0] < end), None)
            if line and state:
                offers.remove(line)
                kept.append(entry)
            elif not any(start < b and a < end and (not weak or not state and not wording.startswith(_NOT_AN_EVENT)) for a, b, weak in spans):
                kept.append(entry)
        return offers + kept

    def offer(self, text, value, wording, date_place=None):
        """``text`` is the quoted entry. ``date_place`` is the place of its date when that is somewhere else."""
        end = min(text.end, text.start + PASSAGE_LIMIT)
        self.claim(text)
        written = dict(value)
        if date_place and date_place[:2] == (text.page, text.key) and text.start <= date_place[2] and date_place[3] <= end:
            date_place = None
        if date_place:
            written["_context"] = date_place
        wording = " ".join(wording.split())[:PASSAGE_LIMIT]
        self.offers.setdefault(text.pk, []).append((text.start, end, written, f"{LABEL}: {wording}"))


def ahead(value, limit):
    return bool(limit and value.get("date_start", "") > limit)


def names_another_day(text, settings, value):
    """True when an entry names another day, which the sentence readers judge better."""
    from .timeline_more_dates import written

    return any(date.get("date_start", value["date_start"]) != value["date_start"] or date["precision"] == "unknown"
               for _, _, date in written(text)) or bool(re.search(r"\d{1,2}\s*월\s*\d{1,2}\s*일|\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b", text))
