"""Register versions and their transcribed paragraphs share the source file's visibility."""

from django.db.models import Q, QuerySet

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from .models import DocumentFamilyVersion, ParagraphAnchor


def visible_family_versions(proceeding: Proceeding) -> QuerySet[DocumentFamilyVersion]:
    """Paper-only versions belong to the case independently of any vault grant."""
    return DocumentFamilyVersion.objects.filter(
        Q(document_version__isnull=True) | Q(document_version__in=scope.all_visible_versions(proceeding)),
        family__proceeding=proceeding,
    )


def visible_paragraphs(proceeding: Proceeding) -> QuerySet[ParagraphAnchor]:
    return ParagraphAnchor.objects.filter(family_version__in=visible_family_versions(proceeding))
