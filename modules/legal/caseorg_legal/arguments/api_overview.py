"""Distinct destinations for one item. Keep case-specific routes and language out of the core inspector."""

from urllib.parse import quote

from django.db.models import Exists, F, OuterRef, Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import EventAccount, EventRelation, RelationSource
from caseorg_core.chronology.services import View, visible_events
from caseorg_core.correspondence.models import EmailMessage
from caseorg_core.correspondence.services.search import mailbox_items
from caseorg_core.documents import scope
from caseorg_core.documents.models import FamilyLink
from caseorg_legal.binders.models import BinderEdition, BinderLeaf, BinderPlacement
from caseorg_legal.register.correspondence_models import CorrespondenceEntry, CorrespondenceEntryVersion
from caseorg_legal.register.visibility import visible_family_versions

from .models import Argument
from .services import visible_uses


def _events(proceeding, version_ids, use_ids):
    """An account may cite a bare passage or a permitted use. Relationships need every source to be visible."""
    cites = Q(anchor__version_id__in=version_ids) | Q(evidence_use_id__in=use_ids)
    here = Q(proceeding=proceeding) | Q(proceeding__isnull=True)
    events = visible_events(proceeding)
    accounts = EventAccount.objects.filter(here, cites).values("event_id")
    related = set()
    relations = (
        EventRelation.objects.filter(
            here, from_event__in=events, to_event__in=events,
            id__in=RelationSource.objects.filter(cites).values("relation_id"),
        )
        .select_related("to_event")
        .prefetch_related(
            "to_event__links",
            Prefetch("sources", queryset=RelationSource.objects.select_related(
                "evidence_use__anchor__version", "anchor__version",
            )),
        )
    )
    view = View(proceeding)
    for relation in relations:
        if view.relation_visible(relation, relation.to_event):
            related.update((relation.from_event_id, relation.to_event_id))
    return events.filter(Q(id__in=accounts) | Q(id__in=related))


def _messages(proceeding, version_ids, deliveries):
    """The message itself or the email that delivered the file. Both ends must be accessible."""
    parents = FamilyLink.objects.filter(
        Q(child_acquisition__isnull=True) | Q(
            child_acquisition__in=scope.visible_acquisitions(proceeding),
            child_acquisition__evidence_item_id=F("child_item_id"),
            child_acquisition__blob_id=F("child_version__blob_id"),
        ),
        child_version_id__in=version_ids, child_version__evidence_item_id=F("child_item_id"),
    ).values("parent_version_id")
    return (
        EmailMessage.objects.filter(
            Q(native_version_id__in=version_ids) | Q(native_version_id__in=parents)
            | Q(correspondence__evidence_item_id__in=deliveries),
            correspondence__evidence_item__in=mailbox_items(proceeding),
            native_version__in=scope.all_visible_versions(proceeding),
            native_version__evidence_item_id=F("correspondence__evidence_item_id"),
        )
        .select_related("correspondence__evidence_item")
        .order_by("correspondence__evidence_item__label")
    )


@api_view(["GET"])
def evidence_overview(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    return Response(overview_groups(proceeding, item))


def overview_groups(proceeding, item, *, record_ids=None):
    """The link picker resolves mail and letters separately to check their classifications."""
    versions = dict(scope.visible_versions(proceeding, item).values_list("id", "blob_id"))
    if not versions:
        return []

    groups = {}

    def add(heading, path, title, reference=""):
        url = f"/c/{proceeding.code}/{path}"
        groups.setdefault(heading, {})[url] = {"url": url, "reference": reference, "title": title}

    uses = visible_uses(proceeding, evidence_item=item)
    use_ids = [use.id for use in uses]
    for use in uses:
        if use.claim_id and use.claim.proceeding_id == proceeding.id:
            claim = use.claim
            add("Allegations", f"claims/{quote(claim.local_id, safe='')}", claim.title, claim.local_id)
        if use.proposition_id and use.proposition.proceeding_id == proceeding.id:
            prop = use.proposition
            add("Propositions", f"analysis/matrix?proposition={quote(prop.local_id, safe='')}", prop.text, prop.local_id)
    for event in _events(proceeding, list(versions), use_ids):
        add("Events", f"chronology?event={event.id}", event.description, event.date_label)
    arguments = Argument.objects.filter(
        proceeding=proceeding, claim__proceeding=proceeding, evidence_links__evidence_use_id__in=use_ids,
    ).distinct()
    for argument in arguments:
        add("Arguments", f"authorities?tab=arguments&arg={argument.id}", argument.title)

    # A copy may open its original message, letter or register file. Never inherit the original's
    # passage links, and never follow a hidden source version through a different visible version.
    files = list(versions)
    if item.copied_from_id:
        originals = scope.all_visible_versions(proceeding).filter(
            evidence_item_id=item.copied_from_id, blob_id__in=versions.values(),
        )
        if item.copied_from_version:
            originals = originals.filter(number=item.copied_from_version)
        files.extend(originals.values_list("id", flat=True))
    register = visible_family_versions(proceeding).filter(
        Q(acquisition__isnull=True) | Q(
            acquisition__in=scope.visible_acquisitions(proceeding),
            acquisition__evidence_item_id=F("document_version__evidence_item_id"),
            acquisition__blob_id=F("document_version__blob_id"),
        ),
        document_version_id__in=files,
    ).select_related("family")
    deliveries = {v.source_correspondence_id for v in register if v.source_correspondence_id}
    for message in _messages(proceeding, files, deliveries):
        if record_ids is not None:
            record_ids["mail"].add(message.pk)
            continue
        mail = message.correspondence
        source = mail.evidence_item
        add("Correspondence", f"correspondence/{quote(source.label, safe='')}", mail.subject or source.title, source.label)

    # Tracked emails are already linked above. Letters without a stored file can be promoted directly.
    letter_files = Q(versions__document_version_id__in=files)
    if not item.copied_from_id or len(files) > len(versions):
        # A blank draft alongside a hidden file must not re-expose that letter.
        stored = CorrespondenceEntryVersion.objects.filter(entry_id=OuterRef("pk"), document_version__isnull=False)
        letter_files |= Q(promoted_evidence=item) & ~Exists(stored)
    letters = CorrespondenceEntry.objects.filter(letter_files, proceeding=proceeding, source_email__isnull=True).distinct()
    for letter in letters:
        if record_ids is not None:
            record_ids["letter"].add(letter.pk)
            continue
        add("Correspondence", f"correspondence/letter-{letter.id}", letter.subject)
    for version in register:
        add("Court documents", f"documents/{version.family_id}", version.family.display_label)
    editions = BinderEdition.objects.filter(
        Q(id__in=BinderLeaf.objects.filter(version_id__in=versions).values("edition_id"))
        | Q(id__in=BinderPlacement.objects.filter(version_id__in=versions).values("edition_id")),
        binder__proceeding=proceeding,
    ).select_related("binder")
    for edition in editions:
        add("Binders", f"binders?edition={edition.id}", f"{edition.binder.title} · Edition {edition.number}")

    return [{"heading": heading, "links": list(rows.values())} for heading, rows in groups.items()]
