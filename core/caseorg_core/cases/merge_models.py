"""Records of merging two people (or organizations) who turned out to be one (plan §10.3).

A merge moves every reference to the merged record onto the kept one; nothing is deleted. A record is merged while
a merge of it has not been undone (``merged_ids``): there is no flag on ``Party`` itself, which keeps the party table
free of a reference to itself. ``PartyMerge`` keeps exactly which rows moved, which were left
(court records and logs that are never edited, or a row the kept record already has), and any alias added, so the
merge can be undone. Undoing is a second row (``undoes``) rather than an edit: these rows are never changed.

Imported by ``cases.models``.
"""

from django.conf import settings
from django.db import models


class PartyMerge(models.Model):
    class Kind(models.TextChoices):
        MERGE = "merge", "Merged"
        UNDO = "undo", "Merge undone"

    kind = models.CharField(max_length=5, choices=Kind.choices, default=Kind.MERGE)
    kept = models.ForeignKey("cases.Party", on_delete=models.PROTECT, related_name="+")
    merged = models.ForeignKey("cases.Party", on_delete=models.PROTECT, related_name="+")
    undoes = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="undone_by")
    moved = models.JSONField(default=list, help_text="[[model label, pk, field]] rows moved to the kept record")
    left = models.JSONField(default=list, help_text="[[model label, pk, field, why]] rows that stayed")
    created = models.JSONField(default=list, help_text="[[model label, pk]] rows the merge added (an alias)")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.merged_id} into {self.kept_id}"


def active_merges():
    """Merges not undone."""
    return PartyMerge.objects.filter(kind=PartyMerge.Kind.MERGE, undone_by__isnull=True)


def merged_ids():
    """Subquery of the ids of records merged into another one (and not undone)."""
    return active_merges().values("merged_id")


def merged_into(party_id: int) -> int | None:
    return active_merges().filter(merged_id=party_id).values_list("kept_id", flat=True).first()
