"""Remove-only demo layer: excerpts and saved timeline views users keep in demo cases.

Chats are never seeded. An excerpt holds anchors (PROTECT), so it goes before citations removes the anchors on
synthetic items, and before demo cases are deleted.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from .models import ChatExcerpt, ChatTimelineView


@transaction.atomic
def remove_synthetic() -> int:
    on_demo = Q(proceeding__is_synthetic=True) | Q(parts__anchor__version__evidence_item__is_synthetic=True)
    n = ChatExcerpt.objects.filter(id__in=ChatExcerpt.objects.filter(on_demo).values("id")).delete()[0]
    return n + ChatTimelineView.objects.filter(proceeding__is_synthetic=True).delete()[0]
