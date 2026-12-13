"""Demo data: the register adds no demo rows, but removes documents recorded in demo cases so they can be
deleted. Runs before the drafts, citations and documents layers, whose rows these entries point at."""

from .models import DocumentFamily, DocumentFamilyVersion, ProceduralEvent


def remove_synthetic() -> int:
    families = DocumentFamily.objects.filter(proceeding__is_synthetic=True)
    ProceduralEvent.objects.filter(proceeding__is_synthetic=True).delete()
    DocumentFamily.objects.filter(related_family__in=families).update(related_family=None)
    versions = DocumentFamilyVersion.objects.filter(family__in=families)
    versions.update(predecessor=None)
    versions.delete()  # with their paragraphs, responses and mappings
    return families.delete()[0]
