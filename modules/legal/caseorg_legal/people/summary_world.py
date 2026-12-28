"""Made-up records for the tests of ``summary``, written straight to the tables: no file is stored or read."""

import itertools
from datetime import UTC, datetime
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue, Party, PartyIdentifier, Proceeding
from caseorg_core.chats.models import ChatParseSettings, ChatParticipant, ChatSource, ParticipantMapping
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRole
from caseorg_core.citations.models import Anchor
from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant, EmailMessage
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.transcripts.models import Transcript
from caseorg_legal.analysis.mention_models import MentionDecision
from caseorg_legal.arguments.models import EvidenceUse

from .models import CaseRole

NOW = datetime(2026, 12, 25, 20, 0, tzinfo=UTC)


class World:
    def __init__(self, code="acme"):
        self.user = get_user_model().objects.create_user(f"user-{code}", password="a-long-test-password")
        self.case = Proceeding.objects.create(label=f"Case {code}", code=code)
        self.n = itertools.count(1)

    def person(self, name, email="", case=None, **extra):
        party = Party.objects.create(name=name, kind="person")
        CaseRole.objects.create(proceeding=case or self.case, party=party, role="witness", **extra)
        if email:
            self.address(party, email)
        return party

    def address(self, party, email, **extra):
        return PartyIdentifier.objects.create(party=party, kind="email", value=email, **extra)

    def claim(self, local_id):
        return ClaimIssue.objects.create(proceeding=self.case, local_id=local_id, title=f"Claim {local_id}")

    # ------------------------------------------------------------ files

    def file(self, kind="pdf", day=None, *, area="", case=None, blob=None, label=None):
        case, n = case or self.case, next(self.n)
        label = label or f"EV-{n:04d}"
        item = EvidenceItem.objects.create(proceeding=case, label=label, title=f"Made-up file {n}", area=area,
                                           document_date=day, created_by=self.user, is_synthetic=True)
        blob = blob or Blob.objects.create(proceeding=case, sha256=uuid4().hex * 2, size=1, media_type="text/plain",
                                           relative_path=uuid4().hex)
        acquisition = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=label,
                                                 request_id=uuid4().hex, created_by=self.user)
        UseGrant.objects.create(acquisition=acquisition, proceeding=case, status="approved")
        version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=label,
                                                 kind=kind, created_by=self.user)
        version.acquisition = acquisition
        version.run = ExtractionRun.objects.create(version=version, generation=1, profile="test", status="ready")
        return version

    def anchor(self, version, run=None):
        return Anchor.objects.create(version=version, run=run or version.run, kind="text", quote="made up",
                                     created_by=self.user)

    def name(self, party, version, outcome="linked", place="page:1", run=None, term="alex"):
        """A reviewer's decision about one name in a file."""
        return MentionDecision.objects.create(
            proceeding=self.case, anchor=self.anchor(version, run), actor=self.user, fingerprint=uuid4().hex,
            locator=place, kind="name", outcome=outcome, party=party,
            provenance={"source_key": place, "term": term})

    # ------------------------------------------------------------ events

    def event(self, day=None, *, precision="day", case=None, claims=(), roles=(), **extra):
        event = Event.objects.create(description="Something made up", date_start=day, created_by=self.user,
                                     precision=precision if day else "unknown", **extra)
        EventLink.objects.create(event=event, proceeding=case or self.case)
        for party, role in roles:
            EventRole.objects.create(event=event, party=party, role=role)
        for claim in claims:
            ClaimEvent.objects.create(event=event, claim=claim)
        return event

    def account(self, event, party=None, version=None, **extra):
        return EventAccount.objects.create(event=event, party=party, precision="unknown", created_by=self.user,
                                           anchor=self.anchor(version) if version else None, **extra)

    # ------------------------------------------------------------ messages

    def email(self, sender, to=(), at=None, *, message_id=None, area="correspondence", blob=None, name=""):
        version = self.file("email", area=area, blob=blob)
        corr = Correspondence.objects.create(evidence_item=version.evidence_item, type="email", subject="Made up",
                                             sent_at=at)
        EmailMessage.objects.create(correspondence=corr, native_version=version, parser_version="test",
                                    message_id=f"{uuid4().hex}@example.test" if message_id is None else message_id)
        people = [("from", sender, name), *(("to", address, "") for address in to)]
        CorrespondenceParticipant.objects.bulk_create([
            CorrespondenceParticipant(correspondence=corr, role=role, position=i, address=address, display_name=shown)
            for i, (role, address, shown) in enumerate(people)])
        return version

    def use(self, version, claim):
        return EvidenceUse.objects.create(
            proceeding=self.case, claim=claim, evidence_item=version.evidence_item, acquisition=version.acquisition,
            anchor=self.anchor(version), direction="supports", author=self.user)

    def chat(self, *senders, zone="America/Vancouver", offset=0):
        """``senders``: (name, person or None, how many messages, when the last one was sent)."""
        version = self.file("chat")
        source = ChatSource.objects.create(version=version, timezone=zone, current_run=version.run, status="ready",
                                           clock_offset_seconds=offset, created_by=self.user)
        ChatParseSettings.objects.create(run=version.run, source=source, parser_version="test", profile_key="test",
                                         spec_sha256="0", timezone=zone, date_order="ymd", settings_sha256="0")
        for name, party, count, last in senders:
            ChatParticipant.objects.create(run=version.run, name=name, message_count=count, last_at=last)
            if party:
                ParticipantMapping.objects.create(source=source, name=name, party=party, updated_by=self.user)
        return source

    # ------------------------------------------------------------ testimony

    def transcript(self, witness, day=None, version=None):
        version = version or self.file()
        return Transcript.objects.create(label=f"TR-{uuid4().hex[:8]}", evidence_item=version.evidence_item,
                                         version=version, run=version.run, witness=witness, taken_on=day,
                                         created_by=self.user)


def at(*parts):
    return datetime(*parts, tzinfo=UTC)


def seal(version, user, **on):
    from caseorg_core.review.models import Restriction

    return Restriction.objects.create(category="sealed", created_by=user, **(on or {"item": version.evidence_item}))


def trash(version):
    EvidenceItem.objects.filter(pk=version.evidence_item_id).update(trashed_at=timezone.now())
