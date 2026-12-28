"""For ``documents.item_uses``: excerpts for court taken from a transcript file."""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Count, Q

from caseorg_core.documents import item_uses
from caseorg_core.transcripts.models import Transcript


def excerpts(user, proceeding, versions) -> dict[int, list[dict]]:
    """One place per transcript, however many excerpts it has. Their notes are private and not repeated."""
    wanted = item_uses.by_item(versions)
    out: dict[int, list[dict]] = defaultdict(list)
    transcripts = (
        Transcript.objects.filter(version_id__in=list(wanted))
        .annotate(taken=Count("excerpts", filter=Q(excerpts__proceeding=proceeding))).filter(taken__gt=0)
        .order_by("label")
    )
    for transcript in transcripts:
        for item_id in wanted[transcript.version_id]:
            out[item_id].append(item_uses.use(
                "excerpts", item_uses.RECORDS, f"Excerpts for court, {transcript.label}",
                f"/c/{proceeding.code}/transcripts?t={transcript.id}", record=transcript.id,
                detail=f"{transcript.taken} {'excerpt' if transcript.taken == 1 else 'excerpts'}"))
    return out
