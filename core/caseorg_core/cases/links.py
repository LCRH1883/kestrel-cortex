"""Linked cases: separate cases that may use the same evidence and see, read-only, how the others use it.

A link only grants sight. Evidence appears in a linked case only once it is used there (an approved grant,
through the ordinary assign path); what is recorded about an item stays in the case where it was recorded.
"""

from django.db import IntegrityError, transaction
from django.db.models import Q

from .models import Proceeding, ProceedingLink


class LinkError(ValueError):
    pass


def links_of(proceeding: Proceeding):
    """Links to cases not in the Trash (a trashed case is hidden from the cases linked to it too)."""
    return (
        ProceedingLink.objects.filter(Q(first=proceeding) | Q(second=proceeding))
        .filter(first__trashed_at__isnull=True, second__trashed_at__isnull=True)
        .select_related("first", "second")
        .order_by("created_at", "id")
    )


def linked_cases(proceeding: Proceeding) -> list[tuple[ProceedingLink, Proceeding]]:
    """Each link with the case at its other end."""
    return [(link, link.other(proceeding.id)) for link in links_of(proceeding)]


def linked_ids(proceeding: Proceeding) -> set[int]:
    return {other.id for _, other in linked_cases(proceeding)}


def create_link(proceeding: Proceeding, other: Proceeding, *, kind: str = "", note: str = "") -> ProceedingLink:
    if other.id == proceeding.id:
        raise LinkError("A case can't be linked to itself.")
    if kind not in ProceedingLink.Kind.values:
        raise LinkError("Unknown kind of link.")
    a, b = sorted([proceeding, other], key=lambda p: p.id)
    try:
        with transaction.atomic():
            return ProceedingLink.objects.create(first=a, second=b, kind=kind, note=note)
    except IntegrityError:
        raise LinkError(f"This case is already linked to {other.label or other.code}.") from None


def update_link(link: ProceedingLink, *, kind: str | None = None, note: str | None = None) -> ProceedingLink:
    if kind is not None:
        if kind not in ProceedingLink.Kind.values:
            raise LinkError("Unknown kind of link.")
        link.kind = kind
    if note is not None:
        link.note = note
    link.save()
    return link


def remove_link(link: ProceedingLink) -> None:
    """Ends the read-only view. Items already used in either case stay there."""
    link.delete()


def case_ref(p: Proceeding) -> dict:
    return {
        "id": p.id, "code": p.code, "label": p.label, "title": p.title,
        "court_file_number": p.court_file_number, "status": p.status,
    }


def link_payload(link: ProceedingLink, proceeding: Proceeding) -> dict:
    return {
        "id": link.id,
        "case": case_ref(link.other(proceeding.id)),
        "kind": link.kind,
        "kind_label": link.get_kind_display() if link.kind else "",
        "note": link.note,
        "created_at": link.created_at.isoformat() if link.created_at else None,
    }
