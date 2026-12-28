"""Mark the quotes whose words the computer read from a picture of the page.

A quote can match that text and still not be what the page says, so a screen words the match differently. For rows on
their way to a screen, after documents.scope and review.policy: nothing is looked up for a row that is not there.
"""

from __future__ import annotations

from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import current_ready_runs
from caseorg_core.documents import scope

SCANNED = (Anchor.Origin.OCR, Anchor.Origin.MIXED)


def mark(proceeding, payloads: list[dict]) -> list[dict]:
    """The same payloads, with ``scan`` on each checked quote in their ``citations`` that was read from a picture."""
    rows = [c for p in payloads for c in p.get("citations") or [] if isinstance(c, dict) and c.get("quote_check")]
    if not rows:
        return payloads
    anchored = {c["anchor_id"] for c in rows if c.get("anchor_id")}
    scanned = set(Anchor.objects.filter(pk__in=anchored, origin__in=SCANNED).values_list("pk", flat=True)) if anchored else set()
    pages = _scanned_pages(proceeding, {c["label"] for c in rows if not c.get("anchor_id") and c.get("label")})

    def is_scan(c: dict) -> bool:
        if c.get("anchor_id"):
            return c["anchor_id"] in scanned
        numbers = pages.get(c.get("label")) or {}
        read = numbers.get(c.get("version") or max(numbers, default=None)) or set()
        return c["page"] in read if c.get("page") else bool(read)

    for payload in payloads:
        if payload.get("citations"):  # copies: the rows may belong to a saved record
            payload["citations"] = [{**c, "scan": True} if isinstance(c, dict) and c.get("quote_check") and is_scan(c) else c
                                    for c in payload["citations"]]
    return payloads


def _scanned_pages(proceeding, labels: set[str]) -> dict[str, dict[int, set[int]]]:
    """{label: {version number: pages read from a picture}} for the files a quote names without a passage."""
    if not labels:
        return {}
    versions = {pk: (label, number) for pk, label, number in scope.all_visible_versions(proceeding).filter(
        evidence_item__label__in=labels).values_list("pk", "evidence_item__label", "number")}
    out: dict[str, dict[int, set[int]]] = {label: {} for label in labels}
    for label, number in versions.values():
        out[label][number] = set()
    for pk, pages in current_ready_runs(list(versions)).values_list("version_id", "ocr_pages"):
        label, number = versions[pk]
        out[label][number] = set(pages or [])
    return out
