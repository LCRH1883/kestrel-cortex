"""The catalogue of document types and a case's own types."""

from __future__ import annotations

import re

from django.db import transaction
from django.utils.text import slugify

from .catalogue import CLASS_LABELS, DOCUMENT_CLASSES, SEED_DOCUMENT_TYPES
from .models import DocumentClass, DocumentType


def ensure_catalogue() -> None:
    """Idempotently seed the 8-class BC Supreme Court civil document catalogue."""
    existing = set(DocumentType.objects.values_list("code", flat=True))
    to_create = []
    for entry in SEED_DOCUMENT_TYPES:
        if entry["code"] in existing:
            continue
        to_create.append(
            DocumentType(
                code=entry["code"],
                name=entry["name"],
                home_class=entry["home_class"],
                form_number=entry.get("form_number", ""),
                aliases=entry.get("aliases", []),
                default_route=entry.get("default_route", ""),
                is_pleading=entry.get("is_pleading", False),
                is_application=entry.get("is_application", False),
                is_order=entry.get("is_order", False),
                sort_order=entry.get("sort_order", 50),
            )
        )
    if to_create:
        DocumentType.objects.bulk_create(to_create, ignore_conflicts=True)


_CLASS_SLUG_TO_NUM: dict[str, int] = {slug: num for num, slug, _ in DOCUMENT_CLASSES}
_CLASS_LABEL_TO_NUM: dict[str, int] = {label.lower(): num for num, _, label in DOCUMENT_CLASSES}
_CLASS_NUM_TO_SLUG: dict[int, str] = {num: slug for num, slug, _ in DOCUMENT_CLASSES}


def _serialize_document_type(dt: DocumentType) -> dict:
    return {
        "id": dt.id,
        "code": dt.code,
        "name": dt.name,
        "home_class": dt.home_class,
        "doc_class": _CLASS_NUM_TO_SLUG.get(dt.home_class, ""),
        "home_class_label": CLASS_LABELS.get(dt.home_class, ""),
        "form_number": dt.form_number,
        "aliases": dt.aliases or [],
        "default_route": dt.default_route,
        "is_pleading": dt.is_pleading,
        "is_application": dt.is_application,
        "is_order": dt.is_order,
        "is_custom": dt.is_custom,
    }


def _parse_doc_class(raw) -> int:
    if isinstance(raw, bool) or raw is None or raw == "":
        raise ValueError("A valid doc_class / home_class (1-8 or class slug) is required.")
    if isinstance(raw, int):
        if raw in DocumentClass.values:
            return raw
        raise ValueError(f"Invalid doc_class: {raw}")
    s = str(raw).strip()
    if s.isdigit():
        num = int(s)
        if num in DocumentClass.values:
            return num
    low = s.lower()
    if low in _CLASS_SLUG_TO_NUM:
        return _CLASS_SLUG_TO_NUM[low]
    if low in _CLASS_LABEL_TO_NUM:
        return _CLASS_LABEL_TO_NUM[low]
    raise ValueError(f"Invalid doc_class: {raw}")


def list_document_types(q: str = "") -> list[dict]:
    ensure_catalogue()
    qs = DocumentType.objects.all()
    rows = []
    term = q.strip().lower()
    for dt in qs:
        haystack = " ".join([dt.name, dt.form_number, dt.code, dt.default_route, *(dt.aliases or [])]).lower()
        if term and term not in haystack:
            continue
        rows.append(_serialize_document_type(dt))
    return rows


@transaction.atomic
def create_document_type(payload: dict) -> dict:
    """Create a custom DocumentType in the data-driven catalogue."""
    ensure_catalogue()
    if not isinstance(payload, dict):
        raise ValueError("Invalid request body.")
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("Document type name is required.")

    raw_class = payload.get("home_class")
    if raw_class is None or raw_class == "":
        raw_class = payload.get("doc_class")
    home_class = _parse_doc_class(raw_class)

    raw_code = (payload.get("code") or "").strip()
    if raw_code:
        code = slugify(raw_code).replace("-", "_")[:50]
        if not code:
            raise ValueError("Invalid document type code.")
        if DocumentType.objects.filter(code=code).exists():
            raise ValueError(f"Document type code '{code}' already exists.")
    else:
        base = (slugify(name).replace("-", "_") or "custom_type")[:45]
        code = base
        suffix = 2
        while DocumentType.objects.filter(code=code).exists():
            tag = f"_{suffix}"
            code = f"{base[: 50 - len(tag)]}{tag}"
            suffix += 1

    raw_aliases = payload.get("aliases")
    if isinstance(raw_aliases, list):
        aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
    elif isinstance(raw_aliases, str):
        aliases = [a.strip() for a in re.split(r"[,;]+", raw_aliases) if a.strip()]
    else:
        aliases = []

    default_route = (payload.get("default_route") or payload.get("rule_reference") or "").strip()[:80]
    form_number = (payload.get("form_number") or "").strip()[:20]

    dt = DocumentType.objects.create(
        code=code,
        name=name[:200],
        home_class=home_class,
        form_number=form_number,
        aliases=aliases,
        default_route=default_route,
        is_pleading=bool(payload.get("is_pleading", home_class == DocumentClass.PLEADINGS)),
        is_application=bool(payload.get("is_application", home_class == DocumentClass.APPLICATIONS)),
        is_order=bool(payload.get("is_order", home_class == DocumentClass.DECISIONS)),
        is_custom=True,
        sort_order=int(payload.get("sort_order") or 90),
    )
    return _serialize_document_type(dt)
