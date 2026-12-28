"""The files of one person for a binder, each once with the reasons it is there, and the draft binder made of them.

``choose`` only picks: it stores nothing and gives a fingerprint of what it found. ``make`` works the same list out
again, refuses when it differs, and hands the ticked files to ``binders.services``, which owns every rule about what
may go in. The result is always a new draft; no existing binder or edition is read or changed.

A file is in the first group that has a reason for it: statements, files behind their events, emails and letters, and
the other files that name them. Of an email held twice only one copy is offered, the evidence copy when there is one.
Items this case may not see are not in the list, and nothing says so. The reasons are never written in the binder.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from urllib.parse import quote

from django.db import transaction

from caseorg_core.chronology.models import EventAccount
from caseorg_core.correspondence.services import visibility
from caseorg_core.correspondence.services.ingest import AREA as MAIL_AREA
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy
from caseorg_core.transcripts import services as transcripts

from ..arguments.api_records import set_link
from ..binders import chat_exhibit_links
from ..binders import services as binders
from ..binders.models import Audience, Binder, BinderEdition, BinderLeaf, ChatExhibitSource, RecordProfile
from ..register.correspondence_models import CorrespondenceEntry
from .summary import LINKED, NAMED, CaseRecords

Kind = DocumentVersion.Kind
MAX_PAGES = 2000
GROUPS = {"statements": "Statements and transcripts", "events": "Files behind their events",
          "messages": "Emails and letters", "names": "Other files that name them"}
MESSAGE_REASONS = {"sent": "They sent it", "received": "They received it"}
NAME_REASONS = {NAMED: "Names them", LINKED: "You linked this file to them"}
NOT_FOR_COURT = {
    policy.PRIVILEGE_ASSERTED: "You marked this not for court.",
    policy.PRIVILEGE_DISPUTED: "Whether this may go to court is disputed.",
    policy.PRIVILEGE_POTENTIAL: "It may be privileged and is not decided yet.",
}
CHANGED_SOURCE = "A chat this copy was made from changed since, so it can't go to court."
CHANGED = "Something changed. Look at the list again."


class BinderError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class _Reasons:
    """{evidence item id: {group: [reason, …]}} for one person."""

    def __init__(self, records: CaseRecords, person: int):
        self.records, self.person, self.case = records, person, records.proceeding
        self.of: dict[int, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        self.dates: dict[int, object] = {}  # where the day of the testimony or message says more than the file's own
        self.loose_letters: list[CorrespondenceEntry] = []
        self._testimony()
        self._events()
        self._messages()
        self._names()
        self._one_copy_of_each_email()

    def add(self, item: int, group: str, reason: str) -> None:
        if reason not in self.of[item][group]:
            self.of[item][group].append(reason)

    def _testimony(self) -> None:
        for item, witness, day in transcripts.visible(self.case).filter(witness__isnull=False).order_by(
                "pk").values_list("evidence_item_id", "witness_id", "taken_on"):
            if self.records.person(witness) == self.person:
                self.add(item, "statements", "They are the witness")
                if day:
                    self.dates[item] = day

    def _events(self) -> None:
        accounts = EventAccount.objects.filter(event__in=self.records.events[self.person]).select_related(
            "event", "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
        ).order_by("event__date_start", "event_id", "pk")
        for account in accounts:
            anchor = account.evidence_use.anchor if account.evidence_use_id else account.anchor
            if anchor is None or not self.records.view.account_visible(account):
                continue
            item, what = anchor.version.evidence_item_id, account.event.description
            if account.party_id and self.records.person(account.party_id) == self.person:
                self.add(item, "statements", f"Their account of: {what}")
            else:
                self.add(item, "events", f"Source of: {what}")

    def _messages(self) -> None:
        messages = self.records.messages
        for item, how in messages.items_with(self.person).items():
            for key in sorted(how, reverse=True):  # sent, then received
                self.add(item, "messages", MESSAGE_REASONS[key])
        sent = messages.letters[self.person]
        received = {int(key.split(":")[1]) for key in messages.received[self.person] if key.startswith("letter:")}
        for letter in CorrespondenceEntry.objects.filter(pk__in=sent | received).order_by("pk"):
            letter.reason = MESSAGE_REASONS["sent" if letter.pk in sent else "received"]
            if letter.promoted_evidence_id is None:
                self.loose_letters.append(letter)
                continue
            self.add(letter.promoted_evidence_id, "messages", letter.reason)
            if day := letter.sent_on or letter.correspondence_date:
                self.dates.setdefault(letter.promoted_evidence_id, day)

    def _names(self) -> None:
        for found in (self.records.files[self.person], self.records.not_files[self.person]):
            for item, why in found.items():
                for key in NAME_REASONS:
                    if key in why:
                        self.add(item, "names", NAME_REASONS[key])
        chats = self.records.messages.wrote_in[self.person]
        copies = ChatExhibitSource.objects.filter(source_version__evidence_item__in=chats).order_by("exhibit_id")
        copied = set()
        for chat, item in copies.values_list("source_version__evidence_item_id", "exhibit__evidence_item_id"):
            if item in self.records.view.sc.item_ids:
                self.add(item, "names", "Exhibit copy of a chat they wrote in")
                copied.add(chat)
        for chat in sorted(chats - copied):
            self.add(chat, "messages", "They wrote in it")

    def _one_copy_of_each_email(self) -> None:
        rows = visibility.messages(self.case).filter(evidence_item__in=list(self.of), email__isnull=False).order_by()
        same = defaultdict(list)
        for item, sent_at, message_id, blob, area in rows.values_list(
                "evidence_item_id", "sent_at", "email__message_id", "email__native_version__blob_id",
                "evidence_item__area"):
            same[message_id or f"bytes:{blob}"].append((area == MAIL_AREA, item))
            if sent_at:
                self.dates[item] = self.records.messages.sent_day(sent_at)
        for copies in same.values():
            (_, kept), *others = sorted(copies)
            for _, item in others:
                for group, reasons in self.of.pop(item).items():
                    for reason in reasons:
                        self.add(kept, group, reason)


def choose(proceeding, person: int) -> dict | None:
    """{groups, rows, fingerprint, max_pages}, the rows in the order offered; None for someone who is not a person of the case."""
    records = CaseRecords(proceeding)
    if person not in records.people:
        return None
    found = _Reasons(records, person)
    versions = {v.evidence_item_id: v for v in scope.all_visible_versions(proceeding).filter(
        evidence_item__in=list(found.of)).select_related("evidence_item__details").order_by("number")}
    pages = dict(ExtractionRun.objects.filter(version__in=list(versions.values()), page_count__isnull=False).order_by(
        "generation").values_list("version_id", "page_count"))  # the newest reading that has a count
    items = [v.evidence_item for v in versions.values()]
    kept_out = _not_for_court(proceeding, items)
    cleared = set(scope.visible_acquisitions(proceeding).filter(
        evidence_item__in=items, grants__proceeding=proceeding, grants__status=UseGrant.Status.APPROVED,
        grants__audience=UseGrant.Audience.SHAREABLE).values_list("evidence_item_id", "blob_id"))
    rows = [_row(records, found, v, pages.get(v.pk), kept_out.get(v.evidence_item_id),
                 (v.evidence_item_id, v.blob_id) in cleared) for v in versions.values()]
    rows += [_letter(records, letter) for letter in found.loose_letters]
    order = list(GROUPS)
    rows.sort(key=lambda r: (order.index(r["group"]), r["date"] is None, r["date"] or "", r["label"], r["key"]))
    facts = [[r[k] for k in ("key", "group", "pages", "not_for_court", "cleared", "problem")] for r in rows]
    digest = hashlib.sha256(json.dumps([proceeding.pk, person, facts]).encode()).hexdigest()
    return {"groups": GROUPS, "rows": rows, "fingerprint": digest, "max_pages": MAX_PAGES}


def _not_for_court(proceeding, items) -> dict[int, str]:
    out = {pk: CHANGED_SOURCE for pk in chat_exhibit_links.item_flags(proceeding, items)}
    for pk, flags in scope.flags_for_items(proceeding, items).items():
        codes = {f["code"] for f in flags}
        if why := next((words for code, words in NOT_FOR_COURT.items() if code in codes), None):
            out[pk] = why
    return out


def _row(records, found, version, pages, kept_out, cleared) -> dict:
    item = version.evidence_item
    reasons = found.of[item.pk]
    group = next(g for g in GROUPS if g in reasons)
    day, precision = found.dates.get(item.pk), "day"
    if day is None:
        details = getattr(item, "details", None)
        day, precision = item.document_date, details.date_precision if details else "day"
    label = quote(item.label, safe="")
    place, problem, fix = "evidence", "", ""
    if version.kind == Kind.CHAT:
        place, fix = "chats", "Open chat"
        problem = "A chat has no pages. Make an exhibit copy of the messages first."
    elif item.area == MAIL_AREA:
        place, fix, problem = "correspondence", "Open it", "It is not in evidence yet. Mark it as evidence first."
    elif not pages:
        problem, fix = "Its pages are not ready yet.", "Open file"
    return {"key": f"v{version.pk}", "label": item.label, "version": version.number,
            "title": item.title, "group": group, "reasons": [r for g in GROUPS for r in reasons.get(g, ())],
            "date": day.isoformat() if day else None, "precision": precision or "day", "pages": pages or None,
            "url": f"{records.base}/{place}/{label}", "not_for_court": kept_out or "", "cleared": cleared,
            "problem": problem, "fix": fix}


def _letter(records, letter) -> dict:
    day = letter.sent_on or letter.correspondence_date
    return {"key": f"letter-{letter.pk}", "label": "", "version": None, "title": letter.subject, "group": "messages",
            "reasons": [letter.reason], "date": day.isoformat() if day else None, "precision": "day", "pages": None,
            "url": f"{records.base}/correspondence/letter-{letter.pk}", "not_for_court": "", "cleared": False,
            "problem": "This letter has no file in evidence yet.", "fix": "Open letter"}


@transaction.atomic
def make(*, proceeding, person, user, title: str, audience: str, keys: list[str], fingerprint: str) -> BinderEdition:
    """A new draft binder of the files ``keys`` in that order, each behind its own tab sheet. All of it or nothing."""
    chosen = choose(proceeding, person.pk)
    if chosen is None or chosen["fingerprint"] != fingerprint:
        raise BinderError(CHANGED, 409)
    offered = {row["key"]: row for row in chosen["rows"] if not row["problem"]}
    if not keys or len(set(keys)) != len(keys) or not offered.keys() >= set(keys):
        raise BinderError("Choose files from the list, each once.")
    rows = [offered[key] for key in keys]
    court = audience == Audience.SHAREABLE
    if court and any(row["not_for_court"] for row in rows):
        raise BinderError("A file that is not for court can't go in a binder for the court or the other side.")
    if sum(row["pages"] for row in rows) > MAX_PAGES:
        raise BinderError(f"At most {MAX_PAGES:,} pages at once. Untick some files.")
    versions = {f"v{v.pk}": v for v in scope.all_visible_versions(proceeding).filter(
        pk__in=[key[1:] for key in keys]).select_related("evidence_item")}
    binder = Binder.objects.create(
        proceeding=proceeding, title=title, audience=audience, created_by=user,
        record_profile=RecordProfile.TRIAL_DOC_BOOK if court else RecordProfile.PRIVATE_PREP)
    edition = binders.new_edition(binder)
    leaf = 1
    try:
        for number, row in enumerate(rows, 1):
            place = {"volume": 1, "tab": str(number), "proceeding": proceeding}
            binders.add_leaves(edition, leaf_start=leaf, kind=BinderLeaf.Kind.COVER, **place)
            binders.add_leaves(edition, leaf_start=leaf + 1, leaf_end=leaf + row["pages"],
                               version=versions[row["key"]], page_start=1, **place)
            leaf += 1 + row["pages"]
    except binders.MappingError as exc:
        raise BinderError(str(exc)) from None
    set_link(user, proceeding, ("person", person), ("binder", edition), linked=True)
    return edition
