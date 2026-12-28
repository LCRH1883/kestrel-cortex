"""Operator controls for new work; not permissions or historical read gates."""

from enum import StrEnum

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class Feature(StrEnum):
    EVIDENCE_LINKING = "evidence-linking"
    TABLES = "tables"
    SPREADSHEET_IMPORT = "spreadsheet-import"
    ENTITY_MATCHING = "entity-matching"
    FACT_EXTRACTION = "fact-extraction"
    SIMILAR_SPELLING = "similar-spelling"
    MEANING_SEARCH = "meaning-search"
    COMBINED_SEARCH = "combined-search"
    PDF_LAYOUT = "pdf-layout"
    ALTERNATE_OCR = "alternate-ocr"
    COMPARISON = "comparison"


def parse_disabled(value: str) -> frozenset[Feature]:
    names = {name.strip() for name in value.split(",")} - {""}
    unknown = names.difference(Feature)
    if unknown:
        raise ImproperlyConfigured(f"Unknown CASEORG_DOCUMENT_INTELLIGENCE_DISABLED features: {', '.join(sorted(unknown))}")
    return frozenset(Feature(name) for name in names)


def enabled(feature: Feature) -> bool:
    return feature not in getattr(settings, "CASEORG_DOCUMENT_INTELLIGENCE_DISABLED", ())
