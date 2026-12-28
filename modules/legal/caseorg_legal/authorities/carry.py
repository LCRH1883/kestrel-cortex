"""Pinpoints follow their passage when the decision's file is replaced (``citations.carry``).

A pinpoint is shared by every case that uses the decision, and its number goes into court documents. So it follows only
when the same words stand under the same, certain number, and only when no case that can open the earlier copy would
lose the passage. Anything else stays, and a person is asked (``copies``).
"""

from __future__ import annotations

from django.db.models import F, Max

from caseorg_core.citations import review_usage
from caseorg_core.documents import scope

from .decision_text import places_of
from .models import AuthorityPinpoint
from .paragraphs import READ, Paragraph

PARA = AuthorityPinpoint.Kind.PARA


def pinpoints_in_use(ids: set[int]) -> set[int]:
    return set(AuthorityPinpoint.objects.filter(anchor_id__in=ids).values_list("anchor_id", flat=True))


def open_to_all(old_version, new_version) -> bool:
    """Every case that can open the earlier copy can also open the new one."""
    old = {p.pk for p in review_usage.cases_seeing(old_version)}
    return old <= {p.pk for p in review_usage.cases_seeing(new_version)}


def covering(run, segments: list[dict]) -> tuple[Paragraph, Paragraph] | None:
    """The first and last paragraph a stored passage lies in; None when it starts before the first number."""
    reading, places = places_of(run)

    def at(segment, offset):
        order = places.get(segment["page"] if segment["page"] is not None else segment["block_key"])
        before = [p for p in reading.paragraphs if (p.mark.block, p.mark.start) <= (order, offset)] if order is not None else []
        return before[-1] if before else None

    first, last = at(segments[0], segments[0]["start"]), at(segments[-1], segments[-1]["end"] - 1)
    return (first, last) if first and last else None


def numbers_of(found: tuple[Paragraph, Paragraph] | None) -> tuple[str, str] | None:
    """(first, last) as a pinpoint stores them, or None unless both numbers are certain."""
    if found is None or any(p.state != READ for p in found):
        return None
    first, last = found
    return first.number, "" if last.number == first.number else last.number


def same_number(pin: AuthorityPinpoint, numbers: tuple[str, str] | None) -> bool:
    return numbers == (pin.start, "" if pin.end == pin.start else pin.end)


def move_pinpoints(old, new, version) -> int:
    pins = list(AuthorityPinpoint.objects.filter(anchor=old))
    if not pins or not open_to_all(old.version, version):
        return 0
    numbers = numbers_of(covering(new.run, new.segments))
    # The page of a law report is not in the copy, so there is nothing to compare: the same words are enough.
    ids = [p.pk for p in pins if p.kind != PARA or same_number(p, numbers)]
    return AuthorityPinpoint.objects.filter(pk__in=ids).update(anchor=new)


def review_pinpoints(proceeding):
    """For "Review citations". A pinpoint whose newest copy some other case cannot open is not one case's to move."""
    visible = AuthorityPinpoint.objects.filter(anchor__version__in=scope.all_visible_versions(proceeding))
    older = visible.annotate(newest=Max("anchor__version__evidence_item__versions__number")).filter(
        anchor__version__number__lt=F("newest")).select_related("anchor__version__evidence_item")
    kept = [p.pk for p in older if not open_to_all(
        p.anchor.version, p.anchor.version.evidence_item.versions.order_by("-number").first())]
    return AuthorityPinpoint.objects.filter(anchor__version__in=scope.all_visible_versions(proceeding)).exclude(pk__in=kept)
