"""What each person of a case can speak to: the claims they are tied to, each through a record someone made.

- A part in an event of the claim (not "Mentioned"), or an account they gave of it that this case may see.
- Testimony marked for the claim in their transcript, by us or by the other side.
- A message they sent, used for the claim.
- A link between the person and the claim made by hand.

Being named in a file is not a reason, and nothing says whether a person helps or hurts. ``summary`` reads the records
once for the whole case and adds each one here; ``person_lines`` then writes out those of one person.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.chronology.models import Event, EventRole, Precision
from caseorg_core.transcripts import services as transcripts

from ..testimony.models import Excerpt

ROLE_KINDS = {EventRole.Role.ACTOR: "took_part", EventRole.Role.AUTHOR: "wrote",
              EventRole.Role.RECIPIENT: "received", EventRole.Role.WITNESS: "witness"}
# In the order they are shown.
REASONS = {
    "took_part": "Took part in this event",
    "wrote": "Wrote, in this event",
    "received": "Received, in this event",
    "witness": "Witness to this event",
    "account": "Gave an account of this event",
    "testimony": "Testimony you marked for this claim",
    "testimony_theirs": "Testimony the other side marked",
    "message": "Their own message, used for this claim",
    "linked": "You linked this claim",
}
ORDER = list(REASONS)
EVENT, EXCERPT, MESSAGE, LINK = "event", "excerpt", "message", "link"


class SpeaksTo:
    def __init__(self):
        # person -> (kind of record, its id) -> why, and which claims it bears on
        self.why: dict[int, dict[tuple[str, int], set[str]]] = defaultdict(lambda: defaultdict(set))
        self.claims_of: dict[int, dict[tuple[str, int], set[int]]] = defaultdict(lambda: defaultdict(set))

    def add(self, person: int, record: tuple[str, int], reason: str, claims=()) -> None:
        self.why[person][record].add(reason)
        self.claims_of[person][record].update(claims)

    def claims(self, person: int) -> set[int]:
        return set().union(*self.claims_of[person].values()) if person in self.claims_of else set()

    def counts(self, person: int) -> dict[str, int]:
        """{reason: how many records}, those present only. An account counts once for each event it is about."""
        found = Counter(reason for reasons in self.why[person].values() for reason in reasons)
        return {reason: found[reason] for reason in ORDER if found[reason]}


def claim_names(proceeding) -> dict[int, dict]:
    """In the case's own order."""
    rows = ClaimIssue.objects.filter(proceeding=proceeding).order_by("order", "local_id", "id")
    return {pk: {"local_id": local_id, "title": title} for pk, local_id, title in
            rows.values_list("pk", "local_id", "title")}


def person_lines(records, person: int) -> dict:
    """{claims: [{local_id, title, records}], no_claim: [records]} for one person: every record behind the claims."""
    speaks, wanted = records.speaks, records.speaks.why[person]
    shown = _records(records, wanted)
    by_claim, loose = defaultdict(list), []
    for key, reasons in wanted.items():
        if key not in shown and key[0] != LINK:
            continue
        claims = speaks.claims_of[person][key]
        line = {**shown.get(key, {"kind": LINK, "title": "", "url": "", "date": None, "date_label": "", "day": ""}),
                "reasons": [REASONS[r] for r in ORDER if r in reasons]}
        for claim in claims:
            by_claim[claim].append(line)
        if not claims:
            loose.append(line)
    names = claim_names(records.proceeding)
    return {"claims": [{**names[pk], "records": _sorted(by_claim[pk])} for pk in names if pk in by_claim],
            "no_claim": _sorted(loose)}


def _sorted(lines: list[dict]) -> list[dict]:
    lines = sorted(lines, key=lambda line: (line["day"] == "", line["day"], line["title"]))
    return [{k: v for k, v in line.items() if k != "day"} for line in lines]


def _records(records, wanted) -> dict[tuple[str, int], dict]:
    ids = defaultdict(list)
    for kind, pk in wanted:
        ids[kind].append(pk)
    found = {}
    for event in Event.objects.filter(pk__in=ids[EVENT]):
        exact = event.precision == Precision.DAY and not event.date_end
        found[EVENT, event.pk] = _line(EVENT, event.description, f"{records.base}/chronology?event={event.pk}",
                                       event.date_start, "" if exact else event.date_label)
    for e in Excerpt.objects.filter(pk__in=ids[EXCERPT]).select_related("transcript"):
        cite = transcripts.cite(e.transcript, (e.from_page, e.from_line), (e.to_page, e.to_line))
        url = f"{records.base}/transcripts?t={e.transcript_id}&at={e.from_page}:{e.from_line}"
        found[EXCERPT, e.pk] = _line(EXCERPT, cite, url, e.transcript.taken_on)
    for email in records.messages.emails_by_item(ids[MESSAGE]):
        found[MESSAGE, email["item"]] = _line(MESSAGE, email["title"], email["url"], email["date"])
    return found


def _line(kind, title, url, day, date_label="") -> dict:
    """``date`` when the day is known exactly, else ``date_label`` in words. ``day`` is only for the order."""
    iso = day.isoformat() if day else ""
    return {"kind": kind, "title": title, "url": url, "day": iso, "date": None if date_label else iso or None,
            "date_label": date_label}
