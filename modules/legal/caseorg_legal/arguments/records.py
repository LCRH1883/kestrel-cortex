"""Resolve case record addresses to live objects and readable destinations. No stored titles or URLs."""

from dataclasses import dataclass
from functools import cached_property
from itertools import islice
from urllib.parse import quote

from django.db.models import F, Q
from django.http import Http404

from caseorg_core.cases import case_people
from caseorg_core.cases.merge_models import kept_id
from caseorg_core.cases.models import ClaimIssue, Party
from caseorg_core.chats.models import ChatReview
from caseorg_core.chats.services.visible import chat_versions
from caseorg_core.chronology.services import visible_events
from caseorg_core.correspondence.models import EmailMessage
from caseorg_core.correspondence.services.search import mailbox_items
from caseorg_core.documents import scope
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.drafts.policy import Evaluator
from caseorg_core.tasks.services import scoped_tasks
from caseorg_legal.analysis.models import FactualProposition, Incident
from caseorg_legal.applications.models import Application
from caseorg_legal.authorities.models import Authority
from caseorg_legal.binders.models import BinderEdition
from caseorg_legal.legislation.models import Section
from caseorg_legal.register.correspondence_models import CorrespondenceClassification, CorrespondenceEntry
from caseorg_legal.register.models import DocumentFamily
from caseorg_legal.register.visibility import visible_family_versions

from .models import Argument


@dataclass(frozen=True)
class Kind:
    group: str
    route: str
    title: str
    key: str = "pk"


KINDS = {
    "case": Kind("This case", "case", "label", "code"),
    "review": Kind("Private imports", "chats?review=", "name"),
    "evidence": Kind("Evidence", "evidence/", "title", "label"),
    "claim": Kind("Claims", "claims/", "title", "local_id"),
    "person": Kind("People", "people?person=", "name"),
    "mail": Kind("Correspondence", "correspondence/", "correspondence__subject", "correspondence__evidence_item__label"),
    "file": Kind("Filed letters", "correspondence/", "title", "label"),
    "letter": Kind("Letters", "correspondence/letter-", "subject"),
    "chat": Kind("Chats", "chats/", "title", "label"),
    "event": Kind("Timeline", "chronology?event=", "description"),
    "task": Kind("Tasks", "tasks?id=", "title"),
    "draft": Kind("Notes and drafts", "drafts/", "title"),
    "binder": Kind("Binders", "binders?edition=", "binder__title"),
    "document": Kind("Court documents", "documents/", "display_label"),
    "application": Kind("Applications", "applications/", "title"),
    "argument": Kind("Arguments", "authorities?tab=arguments&arg=", "title"),
    "authority": Kind("Authorities", "authorities?id=", "style_of_cause"),
    "section": Kind("Legislation", "legislation?section=", "instrument__short_title"),
    "proposition": Kind("Propositions", "analysis/matrix?proposition=", "text", "local_id"),
    "incident": Kind("Incidents", "analysis/incidents/", "label", "local_id"),
}


def field(obj, path):
    for part in path.split("__"):
        obj = getattr(obj, part)
    return obj


def is_note(document) -> bool:
    """A note written in the app (Overview → Notes), as against a Word draft or a drafted document."""
    return document.format == WorkingDocument.Format.MARKDOWN and document.kind == WorkingDocument.Kind.NOTE


def valid_key(kind, key):
    return KINDS[kind].key != "pk" or (key.isascii() and key.isdigit() and 0 < len(key) <= 18)


class Catalog:
    def __init__(self, case, user):
        self.case = case
        self.user = user
        self.queries = {}

    @cached_property
    def evaluator(self):
        return Evaluator(self.user, self.case)

    @cached_property
    def versions(self):
        return scope.all_visible_versions(self.case)

    @cached_property
    def sensitive_letters(self):
        return CorrespondenceEntry.objects.filter(proceeding=self.case, classification__in=(
            CorrespondenceClassification.PRIVILEGED, CorrespondenceClassification.CONFIDENTIAL,
            CorrespondenceClassification.WITHOUT_PREJUDICE,
        ))

    @cached_property
    def mailbox(self):
        return mailbox_items(self.case).exclude(pk__in=self.sensitive_letters.filter(
            source_email__isnull=False).values("source_email_id"))

    def _query(self, kind):
        case = self.case
        if kind == "case":
            return type(case).objects.filter(pk=case.pk)
        if kind == "review":
            return ChatReview.objects.filter(proceeding=case, owner=self.user).only("id", "name")
        if kind == "person":
            return Party.objects.filter(pk__in=case_people.party_ids(case))
        if kind == "event":
            return visible_events(case)
        if kind == "task":
            return scoped_tasks(case)
        if kind == "draft":
            return WorkingDocument.objects.filter(
                proceeding=case, archived_at=None, created_by=self.user,
            ).select_related("head")
        if kind == "binder":
            return BinderEdition.objects.filter(binder__proceeding=case).select_related("binder")
        if kind == "document":
            return DocumentFamily.objects.filter(proceeding=case).filter(
                Q(versions__isnull=True) | Q(versions__in=visible_family_versions(case))
            ).distinct()
        if kind == "file":
            return self.mailbox.filter(correspondence__email__isnull=True,
                                              pk__in=self.versions.values("evidence_item_id"))
        if kind == "mail":
            return EmailMessage.objects.filter(
                correspondence__evidence_item__in=self.mailbox, native_version__in=self.versions,
                native_version__evidence_item_id=F("correspondence__evidence_item_id"),
            ).select_related("correspondence__evidence_item")
        if kind == "letter":
            return CorrespondenceEntry.objects.filter(proceeding=case, source_email=None).exclude(
                pk__in=self.sensitive_letters).filter(
                Q(versions__document_version__isnull=True) | Q(versions__document_version__in=self.versions)
            ).distinct()
        if kind in ("chat", "evidence"):
            versions = chat_versions(case) if kind == "chat" else self.versions
            items = scope.visible_items(case).filter(pk__in=versions.values("evidence_item_id"))
            return (items.filter(area="") if kind == "evidence" else
                    items.filter(versions__chat_source__isnull=False, versions__in=versions).distinct())
        if kind == "authority":
            return Authority.objects.all()
        if kind == "section":
            return Section.objects.select_related("instrument")
        return {"claim": ClaimIssue, "argument": Argument, "application": Application,
                "incident": Incident, "proposition": FactualProposition}[kind].objects.filter(proceeding=case)

    def query(self, kind):
        if kind not in KINDS:
            raise Http404
        if kind not in self.queries:
            self.queries[kind] = self._query(kind)
        return self.queries[kind]

    def allowed(self, kind, obj):
        if kind == "draft":
            return not obj.head_id or self.evaluator.permitted(obj.head)
        if kind in ("evidence", "file", "chat", "mail"):
            item = obj.correspondence.evidence_item if kind == "mail" else obj
            return not scope.flags_for(self.case, item)
        return True

    def permitted_rows(self, kind, qs):
        # Bound memory and evaluate badges in batches, including inherited restrictions.
        rows = qs.iterator(chunk_size=64)
        while batch := list(islice(rows, 64)):
            if kind in ("evidence", "file", "chat", "mail"):
                items = [r.correspondence.evidence_item for r in batch] if kind == "mail" else batch
                flags = scope.flags_for_items(self.case, items)
                for row, item in zip(batch, items):
                    if not flags.get(item.pk):
                        yield row
            else:
                yield from (obj for obj in batch if self.allowed(kind, obj))

    def resolve(self, address):
        if not isinstance(address, str) or len(address) > 160:
            raise Http404
        kind, _, key = address.partition(":")
        if kind not in KINDS or not key or not valid_key(kind, key):
            raise Http404
        if kind == "person":
            key = kept_id(int(key))
        obj = self.query(kind).filter(**{KINDS[kind].key: key}).first()
        if not obj or not self.allowed(kind, obj):
            raise Http404
        return kind, obj

    def destination(self, kind, obj):
        spec = KINDS[kind]
        key = str(field(obj, spec.key))
        name = field(obj, spec.title)
        ref = key if spec.key != "pk" else ""
        if kind == "binder":
            ref = f"Edition {obj.number}"
        elif kind == "section":
            name = name or obj.instrument.code
            ref = f"Section {obj.label} · {obj.heading}"
        elif kind == "authority":
            ref = obj.neutral_citation
        elif kind == "mail":
            name = name or obj.correspondence.evidence_item.title
        elif kind == "event":
            ref = obj.date_label
        group, route = ("Correspondence" if kind in ("letter", "file") else spec.group), spec.route
        if kind == "draft":
            group, route = ("Notes", "notes/") if is_note(obj) else ("Drafts", spec.route)
        url = f"/c/{self.case.code}/{route}"
        if kind == "case":
            name = obj.label or obj.title
        else:
            url += quote(key, safe="")
        return {"key": f"{kind}:{key}", "group": group,
                "title": (name or f"Untitled {kind}")[:300], "reference": ref,
                "url": url}

    def search(self, kind, term):
        qs = self.query(kind)
        spec = KINDS[kind]
        if term:
            match = Q(**{spec.title + "__icontains": term})
            if spec.key != "pk":
                match |= Q(**{spec.key + "__icontains": term})
            if kind == "section":
                match |= Q(heading__icontains=term) | Q(label__iexact=term)
            if kind == "authority":
                match |= Q(neutral_citation__icontains=term)
            qs = qs.filter(match)
        for obj in self.permitted_rows(kind, qs.order_by(spec.title, "pk")):
            yield self.destination(kind, obj)
