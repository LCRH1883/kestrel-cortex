"""Register versions and their transcribed paragraphs share the source file's visibility."""

from django.db.models import Exists, OuterRef, Q, QuerySet

from caseorg_core.cases.models import PleadingParagraph, Proceeding
from caseorg_core.documents import scope

from .models import DocumentFamilyVersion, ParagraphAnchor


def visible_family_versions(proceeding: Proceeding) -> QuerySet[DocumentFamilyVersion]:
    """Paper-only versions belong to the case independently of any vault grant."""
    return DocumentFamilyVersion.objects.filter(
        Q(document_version__isnull=True) | Q(document_version__in=scope.all_visible_versions(proceeding)),
        family__proceeding=proceeding,
    )


def visible_document_ids(proceeding: Proceeding) -> set[int]:
    return set(scope.all_visible_versions(proceeding).values_list("id", flat=True))


def visible_paragraphs(proceeding: Proceeding) -> QuerySet[ParagraphAnchor]:
    return ParagraphAnchor.objects.filter(family_version__in=visible_family_versions(proceeding))


def permitted_pleading_versions(proceeding):
    """The recorded acquisition must remain permitted when the filing cites one."""
    return visible_family_versions(proceeding).filter(
        Q(acquisition__isnull=True) | Q(acquisition__in=scope.visible_acquisitions(proceeding))
    )


def current_pleading_versions(proceeding, *, standing=None):
    """The permitted wording in force, including supplements, excluding replaced or ended filings."""
    from .operative import standing_in

    passed, instead = standing_in(proceeding) if standing is None else standing
    in_force = Q(is_current=True, status=DocumentFamilyVersion.Status.ACTIVE)
    return permitted_pleading_versions(proceeding).filter(
        (in_force & ~Q(id__in=passed)) | Q(id__in=instead) if passed or instead else in_force
    ).exclude(role__in=(DocumentFamilyVersion.Role.PROPOSED, DocumentFamilyVersion.Role.DRAFT_LETTER))


def permitted_pleading_paragraphs(proceeding, versions=None):
    if versions is None:
        versions = permitted_pleading_versions(proceeding)
    return ParagraphAnchor.objects.filter(family_version__in=versions).filter(
        Q(anchor__isnull=True) | Q(anchor__version__in=scope.all_visible_versions(proceeding))
    )


def visible_legacy_pleadings(proceeding, paragraph_ids, *, versions=None, paragraphs=None):
    """Apply register provenance to legacy mirrors, including when reading allowed history."""
    if versions is None:
        versions = permitted_pleading_versions(proceeding)
    if paragraphs is None:
        paragraphs = permitted_pleading_paragraphs(proceeding, versions)
    bridges = Q(pleading_version_id=OuterRef("version_id")) | Q(
        pleading_version__isnull=True, family__pleading_version_id=OuterRef("version_id")
    )
    registered = DocumentFamilyVersion.objects.filter(bridges, family__proceeding=proceeding)
    anchored = ParagraphAnchor.objects.filter(
        pleading_paragraph_id=OuterRef("pk"), family_version__family__proceeding=proceeding
    )
    return PleadingParagraph.objects.filter(pk__in=paragraph_ids, version__proceeding=proceeding).filter(
        ~Exists(registered) | Exists(versions.filter(bridges)),
        ~Exists(anchored) | Exists(paragraphs.filter(pleading_paragraph_id=OuterRef("pk"))),
    )
