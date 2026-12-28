"""The messages each person of a case sent, for ``summary``: emails, letters written up in Correspondence, and chats.

- An email is theirs when its From address is one recorded for them. An address recorded for two people of the case
  is nobody's here, as with a phone number two people share in chats. A sender matched by name only never counts.
- An email held twice (in the mailbox and as an evidence copy, or received from two sources) counts once, by its
  Message-ID, or by its bytes when it has none.
- A letter counts by the person chosen as its sender, or by a recorded address; a draft was not sent.
- Messages someone only received are kept apart.

``search.people_filter`` (``person:``) has its own, wider rule: it also finds unconfirmed name matches.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.db.models import F, Max, OuterRef, Q, Subquery
from django.db.models.functions import Lower

from caseorg_core.cases.models import PartyIdentifier, ProceedingParty
from caseorg_core.cases.party_models import normalize_identifier
from caseorg_core.chats.models import ChatMention, ChatMessage, ChatParseSettings, ChatParticipant
from caseorg_core.chats.services import people as chat_people
from caseorg_core.chats.services import visible as chats_visible
from caseorg_core.correspondence.models import CorrespondenceParticipant, CorrespondenceReceiptSettings
from caseorg_core.correspondence.services import receipt, visibility
from caseorg_core.correspondence.services.ingest import AREA
from caseorg_core.documents import scope

from ..register.correspondence_models import CorrespondenceEntry

Email = PartyIdentifier.Kind.EMAIL
Role = CorrespondenceParticipant.Role
Entry = CorrespondenceEntry
RECEIVED = (Role.TO, Role.CC, Role.BCC)
NOT_SENT = (Entry.Status.DRAFT, Entry.Status.READY_FOR_SIGNATURE)


class Messages:
    def __init__(self, records):
        self.records = records
        self.case = records.proceeding
        self.base = f"/c/{quote(self.case.code, safe='')}"
        self.emails: dict[int, dict[str, int]] = defaultdict(dict)  # person -> message -> an evidence item that holds it
        self.letters: dict[int, set] = defaultdict(set)
        self.chats: dict[int, int] = defaultdict(int)
        self.wrote_in: dict[int, set[int]] = defaultdict(set)  # person -> the chats, as evidence item ids
        self.received: dict[int, set] = defaultdict(set)
        self.senders_of: dict[int, set[int]] = defaultdict(set)  # evidence item id -> who sent that email
        self.addresses = self._addresses()
        self._read_emails()
        self._read_letters()
        self._read_chats()

    def _addresses(self) -> dict[str, int]:
        owners: dict[str, set[int]] = defaultdict(set)
        rows = PartyIdentifier.objects.filter(party_id__in=self.records.recorded_ids, kind=Email).exclude(
            source=PartyIdentifier.Source.AI, verified=False).values_list("normalized", "party_id")
        for address, party in rows:
            if address:
                owners[address].add(self.records.person(party))
        return {address: next(iter(who)) for address, who in owners.items() if len(who) == 1}

    # ---------------------------------------------------------------- emails

    def _read_emails(self) -> None:
        rows = (CorrespondenceParticipant.objects.filter(
                    role__in=(Role.FROM, *RECEIVED), correspondence__in=visibility.messages(self.case),
                    correspondence__email__isnull=False)
                .annotate(folded=Lower("address")).filter(folded__in=list(self.addresses)).order_by()
                .values_list("folded", "role", "correspondence__evidence_item_id", "correspondence__sent_at",
                             "correspondence__email__message_id", "correspondence__email__native_version__blob_id",
                             "correspondence__evidence_item__area", "correspondence__evidence_item__label"))
        for address, role, item, sent_at, message_id, blob, area, label in rows:
            person = self.addresses[address]
            key = message_id or f"bytes:{blob}"
            if role in RECEIVED:
                self.received[person].add(key)
                continue
            self.emails[person][key] = min(item, self.emails[person].get(key, item))
            self.senders_of[item].add(person)
            self.offer_email([person], item, sent_at, area, label)
        for person, keys in self.emails.items():
            self.received[person].difference_update(keys)  # a copy to oneself is not a message received

    def offer_email(self, people, item: int, sent_at: datetime | None, area: str, label: str) -> None:
        if sent_at is None or sent_at > self.records.now:
            return
        self.records.latest.offer(people, self.sent_day(sent_at), "email", item, self._email_url(area, label))

    def sent_day(self, sent_at: datetime | None):
        return receipt.local_sent_date(SimpleNamespace(sent_at=sent_at), self.records.receipt_settings)

    def _email_url(self, area: str, label: str) -> str:
        return f"{self.base}/{'correspondence' if area == AREA else 'evidence'}/{quote(label, safe='')}"

    def emails_by_item(self, items) -> list[dict]:
        """Visible emails written out, the newest first."""
        rows = visibility.messages(self.case).filter(evidence_item__in=list(items), email__isnull=False).order_by(
            F("sent_at").desc(nulls_last=True), "evidence_item_id")
        return [{"item": item, "label": label, "title": subject or "(no subject)", "date": self.sent_day(sent_at),
                 "url": self._email_url(area, label)}
                for item, label, subject, sent_at, area in rows.values_list(
                    "evidence_item_id", "evidence_item__label", "subject", "sent_at", "evidence_item__area")]

    def items_with(self, person: int) -> dict[int, set[str]]:
        """{evidence item id: {"sent", "received"}}: every visible copy of an email from or to their addresses."""
        own = [address for address, who in self.addresses.items() if who == person]
        found: dict[int, set[str]] = defaultdict(set)
        rows = CorrespondenceParticipant.objects.filter(
            role__in=(Role.FROM, *RECEIVED), correspondence__in=visibility.messages(self.case),
            correspondence__email__isnull=False).annotate(folded=Lower("address")).filter(folded__in=own).order_by()
        for role, item in rows.values_list("role", "correspondence__evidence_item_id"):
            found[item].add("sent" if role == Role.FROM else "received")
        return found

    def name_in_emails(self, named: dict[int, set[int]]) -> None:
        """``named``: {evidence item id: people whose name was confirmed in it}, for the items that are emails."""
        rows = visibility.messages(self.case).filter(evidence_item__in=list(named), email__isnull=False).order_by()
        for item, *rest in rows.values_list("evidence_item_id", "sent_at", "evidence_item__area",
                                            "evidence_item__label"):
            self.offer_email(named[item], item, *rest)

    # ---------------------------------------------------------------- letters

    def _read_letters(self) -> None:
        """Letters recorded with a sender. One made from an imported email is that email, which is already counted."""
        items = scope.visible_items(self.case)
        entries = Entry.objects.filter(proceeding=self.case, source_email=None).exclude(
            status__in=NOT_SENT).exclude(channel=Entry.Channel.MEMO).filter(
            Q(promoted_evidence=None) | Q(promoted_evidence__in=items),
            Q(versions__document_version=None)
            | Q(versions__document_version__in=scope.all_visible_versions(self.case)),
        ).distinct().order_by()
        roles = dict(ProceedingParty.objects.filter(proceeding=self.case).values_list("id", "party_id"))
        for entry in entries.only("id", "from_entries", "to_entries", "cc_entries", "correspondence_date", "sent_on"):
            senders = self._people_in(entry.from_entries, roles)
            for person in self._people_in([*(entry.to_entries or []), *(entry.cc_entries or [])], roles) - senders:
                self.received[person].add(f"letter:{entry.pk}")
            for person in senders:
                self.letters[person].add(entry.pk)
            self.records.latest.offer(senders, entry.sent_on or entry.correspondence_date, "letter", entry.pk,
                                      f"{self.base}/correspondence/letter-{entry.pk}")

    def _people_in(self, entries, roles: dict[int, int]) -> set[int]:
        """People chosen by hand, else a recorded address. A group ("Defendants") names no one in particular."""
        found = set()
        for e in entries or []:
            chosen = {"person": e.get("id"), "party": roles.get(e.get("id"))}.get(e.get("kind"))
            person = (self.records.person(chosen) if chosen
                      else self.addresses.get(normalize_identifier(Email, e.get("email") or "")))
            if person in self.records.people:
                found.add(person)
        return found

    # ---------------------------------------------------------------- chats

    def _read_chats(self) -> None:
        sources = {s.current_run_id: s for s in chats_visible.sources(self.case) if s.current_run_id}
        ids = {s.id for s in sources.values()}
        who = chat_people.parties_for(ids, ids, proceeding=self.case)
        zones = {s.run_id: s.reading_timezone for s in ChatParseSettings.objects.filter(
            run__in=list(sources)).only("run_id", "timezone", "profile_spec")}
        late = {}
        for p in ChatParticipant.objects.filter(run__in=list(sources)):
            source = sources[p.run_id]
            known = who.get(source.id, {})
            hit = known.get((p.name, p.phone)) or known.get((p.name, ""))
            person = self.records.person(hit["party"]) if hit and hit["party"] else None
            if person not in self.records.people:
                continue
            self.chats[person] += p.message_count
            if p.message_count:
                self.wrote_in[person].add(source.version.evidence_item_id)
            if p.last_at and self._corrected(source, p.last_at) > self.records.now:
                late[p.pk] = (person, source)  # a wrong clock: use the latest message that is not in the future
            else:
                self._offer_chat(person, source, p.last_at, zones)
        if late:
            earlier = Q()
            for pk, (_, source) in late.items():
                limit = self.records.now - timedelta(seconds=source.clock_offset_seconds)
                earlier |= Q(participant=pk, sent_at__lte=limit)
            rows = ChatMessage.objects.filter(earlier).order_by().values_list("participant_id")
            for pk, last in rows.annotate(last=Max("sent_at")):
                self._offer_chat(*late[pk], last, zones)
        self._read_chat_names(sources, zones)

    def _read_chat_names(self, sources, zones) -> None:
        """Messages in which a person's name was confirmed: they come up there, though they did not write them."""
        same = ChatMessage.objects.filter(run_id=OuterRef("source__current_run_id"), seq=OuterRef("seq"),
                                          raw_sha256=OuterRef("raw_sha256"))
        by_id = {s.id: s for s in sources.values()}
        rows = ChatMention.objects.filter(
            proceeding=self.case, source__in=list(by_id), status=ChatMention.Status.CONFIRMED, party__isnull=False,
        ).order_by().annotate(at=Subquery(same.values("sent_at")[:1])).values_list("party_id", "source_id", "at")
        for party, source, at in rows:
            self._offer_chat(self.records.person(party), by_id[source], at, zones)

    @staticmethod
    def _corrected(source, at: datetime) -> datetime:
        return at + timedelta(seconds=source.clock_offset_seconds)

    def _offer_chat(self, person, source, at: datetime | None, zones) -> None:
        if at is None or person not in self.records.people or self._corrected(source, at) > self.records.now:
            return
        zone = ZoneInfo(zones.get(source.current_run_id) or source.timezone)
        label = quote(source.version.evidence_item.label, safe="")
        self.records.latest.offer([person], self._corrected(source, at).astimezone(zone).date(), "chat",
                                  source.version.evidence_item_id, f"{self.base}/chats/{label}")


def settings_and_zone():
    settings = CorrespondenceReceiptSettings.current()
    try:
        return settings, receipt.parse_timezone(settings.timezone)
    except ValueError:
        return settings, ZoneInfo("UTC")  # as receipt.local_sent_date does
