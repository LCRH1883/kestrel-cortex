"""What a case's records say about each of its people: counts, and the latest date they come up.

The one place that decides which records are a person's. It reads the whole case once, one pass per kind of record,
and groups in Python, so the number of queries is the same for three people as for three hundred. Nothing is stored.

- **Files**: a person confirmed their name in it, it is a source of one of their events, it is their transcript, or it
  was linked to them by hand. Emails and chats are messages, not files.
- **Messages**: what they sent (``person_messages``). Messages they only received are given apart.
- **Events**: those of their Events tab (``chronology.services.timeline``).
- **Claims**: reached only through a record someone made (``speaks_to``), never through being named or being a party
  to the claim.
- **Statements**: their transcripts and the accounts they gave that have a source (``statements``).

Everything is read through ``documents.scope`` before it is counted, so a sealed, trashed or not permitted item is
neither counted nor dated, and nothing says that something was left out. Items marked not for court do count: these
are the user's own lists. Records of a merged person count for the person kept.
"""

from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote

from django.db.models import Exists, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone

from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.merge_models import active_merges
from caseorg_core.cases.models import ClaimIssue, Party
from caseorg_core.chronology.guards import cited
from caseorg_core.chronology.models import ClaimEvent, EventAccount, EventRole
from caseorg_core.chronology.services import View, visible_events
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.sync.identity import pks_for_uuids
from caseorg_core.transcripts import places
from caseorg_core.transcripts import services as transcripts

from ..analysis.mention_models import MentionDecision
from ..arguments.models import EvidenceUse, RecordLink
from ..testimony.models import Excerpt, ExcerptIssue
from .last_mentioned import Latest
from .person_messages import Messages, settings_and_zone
from .speaks_to import EVENT, EXCERPT, LINK, MESSAGE, ROLE_KINDS, SpeaksTo, claim_names
from .statements import Statements

Kind = DocumentVersion.Kind
MESSAGE_KINDS = (Kind.EMAIL, Kind.MAILBOX, Kind.CHAT)
LINKED_FILES = ("evidence", "file")  # RecordLink kinds that are files: evidence and filed letters
# Why a file is theirs, in the order shown.
NAMED, SOURCE, TESTIMONY, LINKED = "named", "source", "testimony", "linked"


class CaseRecords:
    def __init__(self, proceeding, *, now=None):
        self.proceeding = proceeding
        self.now = now or timezone.now()
        self.receipt_settings, zone = settings_and_zone()
        self.latest = Latest(self.now.astimezone(zone).date())
        self.base = f"/c/{quote(proceeding.code, safe='')}"
        self.view = View(proceeding)  # its source check reads the visible copies once

        self.merges = dict(active_merges().values_list("merged_id", "kept_id"))
        self.people = {self.person(pk) for pk in case_people.party_ids(proceeding)}
        # Their own records and those merged into them: some rows are never moved by a merge.
        self.recorded_ids = self.people | {pk for pk in self.merges if self.person(pk) in self.people}

        self.files: dict[int, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))  # person -> item -> why
        self.not_files: dict[int, dict[int, set[str]]] = defaultdict(dict)  # the same for messages and unseen items
        self.events: dict[int, set[int]] = defaultdict(set)
        self.speaks = SpeaksTo()
        self.statements = Statements(self)
        self.testimony: dict[int, set[int]] = defaultdict(set)  # person -> items that are their dated transcript
        self.messages = Messages(self)
        self._read_events()
        self._read_testimony()
        self._read_names()
        self._read_links()
        self._read_message_uses()
        self._keep_files()
        self.claim_names = claim_names(proceeding)

    def person(self, party_id: int) -> int:
        return name_rejections.resolve(party_id, self.merges)

    def member(self, party_id: int | None) -> int | None:
        """The person of the case this record stands for, or None."""
        person = self.person(party_id) if party_id else None
        return person if person in self.people else None

    def _add_file(self, party_id: int | None, item: int, why: str) -> None:
        if person := self.member(party_id):
            self.files[person][item].add(why)

    # ---------------------------------------------------------------- events

    def _read_events(self) -> None:
        events = {e.pk: e for e in visible_events(self.proceeding).defer("description", "notes")}
        archived = [pk for pk, e in events.items() if e.archived_at]
        for pk in set(archived) - set(cited(archived)):  # one a court record cites stays in every list
            del events[pk]

        parts = []  # (event, person, why) for all but those only mentioned in it
        involved: dict[int, set[int]] = defaultdict(set)
        here = {"event__links__proceeding": self.proceeding}
        for event, party, role in EventRole.objects.filter(**here).values_list("event_id", "party_id", "role"):
            self._involve(involved, event, party)
            if role in ROLE_KINDS:
                parts.append((event, self.member(party), ROLE_KINDS[role]))
        sources: dict[int, set[int]] = defaultdict(set)
        accounts = EventAccount.objects.filter(**here).select_related(
            "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item").defer("wording", "notes")
        accounts = list(accounts)
        places.prime([a.evidence_use.anchor if a.evidence_use_id else a.anchor for a in accounts])
        for account in accounts:
            if not self.view.account_visible(account):
                continue
            if account.party_id:
                self._involve(involved, account.event_id, account.party_id)
                parts.append((account.event_id, self.member(account.party_id), "account"))
            anchor = account.evidence_use.anchor if account.evidence_use_id else account.anchor
            if account.party_id and account.event_id in events:
                self.statements.add_account(self.member(account.party_id), account, anchor)
            if anchor:
                sources[account.event_id].add(anchor.version.evidence_item_id)

        for pk, event in events.items():
            for person in involved[pk]:
                self.events[person].add(pk)
                for item in sources[pk]:
                    self.files[person][item].add(SOURCE)
            self.latest.offer_event(involved[pk], event, f"{self.base}/chronology?event={pk}")
        links = ClaimEvent.objects.filter(claim__proceeding=self.proceeding, event__in=list(events))
        claims: dict[int, set[int]] = defaultdict(set)
        for event, claim in links.values_list("event_id", "claim_id"):
            claims[event].add(claim)
        for event, person, why in parts:
            if person and event in events:
                self.speaks.add(person, (EVENT, event), why, claims[event])

    def _involve(self, found: dict[int, set[int]], event: int, party_id: int) -> None:
        if person := self.member(party_id):
            found[event].add(person)

    # ---------------------------------------------------------------- testimony

    def _read_testimony(self) -> None:
        visible = transcripts.visible(self.proceeding).filter(witness__isnull=False)
        for pk, item, witness, day, *cited in visible.order_by("pk").values_list(
                "pk", "evidence_item_id", "witness_id", "taken_on", "label", "first_page", "last_page"):
            person = self.member(witness)
            if person is None:
                continue
            self.files[person][item].add(TESTIMONY)
            url = f"{self.base}/transcripts?t={pk}"
            self.statements.add_transcript(person, *cited, day, url)
            if day:
                self.testimony[person].add(item)
                self.latest.offer({person}, day, "testimony", pk, url)
        marked = ExcerptIssue.objects.filter(
            excerpt__proceeding=self.proceeding, claim__proceeding=self.proceeding, excerpt__transcript__in=visible)
        for witness, excerpt, side, claim in marked.order_by().values_list(
                "excerpt__transcript__witness_id", "excerpt_id", "excerpt__side", "claim_id"):
            if person := self.member(witness):
                why = "testimony" if side == Excerpt.Side.OURS else "testimony_theirs"
                self.speaks.add(person, (EXCERPT, excerpt), why, [claim])

    # ---------------------------------------------------------------- confirmed names

    def _read_names(self) -> None:
        """Names a person confirmed in a text. The newest decision about one place in a file is the one that holds,
        and one made on an earlier reading goes back to review once that name is ruled out for the person."""
        newer = ExtractionRun.objects.filter(version_id=OuterRef("anchor__version_id"),
                                             status=ExtractionRun.Status.READY,
                                             generation__gt=OuterRef("anchor__run__generation"))
        rows = (MentionDecision.objects.filter(proceeding=self.proceeding, kind=MentionDecision.Kind.NAME)
                .annotate(source_key=KeyTextTransform("source_key", "provenance"),
                          term=KeyTextTransform("term", "provenance"), carried=Exists(newer))
                .order_by("created_at", "id")
                .values_list("anchor__version_id", "locator", "source_key", "fingerprint", "party_id", "term",
                             "carried", "anchor__version__evidence_item_id", "anchor__version__blob_id"))
        holds = {(version, locator, key or fingerprint): rest for version, locator, key, fingerprint, *rest in rows}
        ruled_out = name_rejections.active_pairs(self.proceeding, self.merges)
        self.named_in: dict[int, set[int]] = defaultdict(set)
        for party, term, carried, item, blob in holds.values():
            if party is None or (item, blob) not in self.view.sc.pairs:
                continue
            person = self.person(party)
            if person in self.people and not (carried and (person, term) in ruled_out):
                self.files[person][item].add(NAMED)
                self.named_in[item].add(person)
        self.messages.name_in_emails(self.named_in)

    # ---------------------------------------------------------------- links made by hand, and uses of their emails

    def _read_links(self) -> None:
        links = RecordLink.objects.filter(proceeding=self.proceeding).filter(
            Q(first_kind="person") | Q(second_kind="person"))
        pairs = []
        for link in links:
            ends = [(link.first_kind, link.first_uuid), (link.second_kind, link.second_uuid)]
            for (kind, uid), (other, target) in (ends, ends[::-1]):
                if kind == "person" and other in ("claim", *LINKED_FILES):
                    pairs.append((uid, other, target))
        parties = pks_for_uuids(Party, {uid for uid, _, _ in pairs})
        claims = pks_for_uuids(ClaimIssue, {t for _, other, t in pairs if other == "claim"})
        items = pks_for_uuids(EvidenceItem, {t for _, other, t in pairs if other in LINKED_FILES})
        own = set(ClaimIssue.objects.filter(proceeding=self.proceeding, pk__in=claims.values())
                  .values_list("pk", flat=True))
        for uid, other, target in pairs:
            if other == "claim" and claims.get(target) in own:
                if person := self.member(parties.get(uid)):
                    self.speaks.add(person, (LINK, claims[target]), "linked", [claims[target]])
            elif other in LINKED_FILES and target in items:
                self._add_file(parties.get(uid), items[target], LINKED)

    def _read_message_uses(self) -> None:
        # Permitted uses are read once for the whole case (``use_ids``). Asking for these emails inside that query
        # took over two seconds on a large case.
        uses = EvidenceUse.objects.filter(proceeding=self.proceeding, claim__isnull=False).order_by()
        for pk, item, claim in uses.values_list("pk", "evidence_item_id", "claim_id"):
            if item in self.messages.senders_of and pk in self.view.sc.use_ids:
                for person in self.messages.senders_of[item]:
                    self.speaks.add(person, (MESSAGE, item), "message", [claim])

    # ---------------------------------------------------------------- files

    def _keep_files(self) -> None:
        """Only items this case may see that are not messages, and the date each one bears."""
        wanted = set().union(*self.files.values()) & self.view.sc.item_ids if self.files else set()
        message = DocumentVersion.objects.filter(evidence_item=OuterRef("pk"), kind__in=MESSAGE_KINDS)
        rows = {pk: rest for pk, *rest in EvidenceItem.objects.filter(pk__in=wanted).exclude(Exists(message))
                .order_by().values_list("pk", "label", "document_date", "details__date_precision")}
        holders: dict[int, set[int]] = defaultdict(set)
        for person, items in self.files.items():
            for item in items.keys() - rows.keys():
                self.not_files[person][item] = items.pop(item)
            for item in items.keys() - self.testimony[person]:  # their testimony is dated by the day it was given
                holders[item].add(person)
        for item, people in holders.items():
            label, day, precision = rows[item]
            self.latest.offer(people, day, "document", item, f"{self.base}/evidence/{quote(label, safe='')}",
                              precision=precision or "day")

    # ---------------------------------------------------------------- the answer

    def row(self, person: int) -> dict:
        m, names = self.messages, self.claim_names
        claims = self.speaks.claims(person)
        return {"files": len(self.files[person]), "emails": len(m.emails[person]), "letters": len(m.letters[person]),
                "chat_messages": m.chats[person], "received": len(m.received[person]),
                "events": len(self.events[person]), "claims": [names[pk] for pk in names if pk in claims], "tied": self.speaks.counts(person),
                "statements": self.statements.of(person), "last": self.latest.payload(person)}


def for_case(proceeding, *, now=None) -> dict[int, dict]:
    """{party id: counts and last mentioned} for every person of the case, those with nothing recorded included."""
    records = CaseRecords(proceeding, now=now)
    return {person: records.row(person) for person in sorted(records.people)}
