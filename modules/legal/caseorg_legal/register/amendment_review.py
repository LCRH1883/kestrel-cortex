"""Drafts and applications that rely on an allegation whose paragraph changed. They are named, never edited."""

from __future__ import annotations

from .models import ReviewQueueItem


def _applications(proceeding, claim_ids) -> list[str]:
    from caseorg_legal.applications.models import Application

    closed = (Application.Status.HEARD, Application.Status.DECIDED, Application.Status.WITHDRAWN,
              Application.Status.RESOLVED)
    return list(
        Application.objects.filter(proceeding=proceeding, requests__claim_id__in=claim_ids)
        .exclude(status__in=closed).order_by("title", "id").distinct().values_list("title", flat=True)
    )


def _drafts(proceeding, local_ids) -> list[str]:
    from caseorg_core.drafts.models import NoteBlockLink

    links = NoteBlockLink.objects.filter(
        document__proceeding=proceeding, document__archived_at__isnull=True,
        target_kind=NoteBlockLink.TargetKind.CLAIM, target_ref__in=local_ids,
    )
    return sorted(set(links.values_list("document__title", flat=True)))


def citing_work(mapping, held, old_label: str) -> list[tuple[str, str, str]]:
    """[(category, title, detail)] for the mapping's old paragraph."""
    if not held.claims:
        return []
    proceeding = mapping.family.proceeding
    local_ids = [c.claim.local_id for c in held.claims]
    about, name = ", ".join(local_ids), mapping.family.display_label
    out = []
    for category, noun, titles in (
        (ReviewQueueItem.Category.APPLICATION, "Applications",
         _applications(proceeding, [c.claim_id for c in held.claims])),
        (ReviewQueueItem.Category.DRAFT, "Drafts", _drafts(proceeding, local_ids)),
    ):
        if titles:
            out.append((
                category,
                f"{noun} relying on {name} {old_label} ({mapping.get_kind_display()})"[:240],
                f"{noun} that rely on {about}: {'; '.join(titles)}.\n"
                "Check their wording against the amended paragraph. Nothing in them was changed.",
            ))
    return out
