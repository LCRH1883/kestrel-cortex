"""Places and things: where something happened, an object, a document nobody holds, or anything else that is not a
person (plan CF2, CF6).

A ``Thing`` is never a party: it has its own table, so it can never be chosen as a party to a claim. Like a person it
is one record that can appear in several cases; ``ProceedingThing`` puts it in a case, and only things in a case are
listed or linked there. ``EventThing`` says how a thing is involved in an event of the chronology.

Merging two records of the same thing keeps a ``ThingMerge`` row (see ``things_merge``); the merged record is hidden
while that merge is not undone, so there is no flag on ``Thing`` itself.

Imported by ``cases.models``.
"""

from django.conf import settings
from django.db import models


class Thing(models.Model):
    class Kind(models.TextChoices):
        PLACE = "place", "Place"
        OBJECT = "object", "Object"
        DOCUMENT_NOT_HELD = "document_not_held", "Document not held"
        OTHER = "other", "Other"

    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OTHER)
    name = models.CharField(max_length=300)
    short_name = models.CharField(max_length=120, blank=True, default="")
    aliases = models.JSONField(default=list, blank=True, help_text="Other names it is known by")
    address = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name

    def names(self) -> list[str]:
        """Every name it is known by, without blanks or repeats (case-insensitive)."""
        out, seen = [], set()
        for n in [self.name, self.short_name, *(self.aliases or [])]:
            n = str(n or "").strip()
            if n and n.casefold() not in seen:
                seen.add(n.casefold())
                out.append(n)
        return out


class ProceedingThing(models.Model):
    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="thing_links")
    thing = models.ForeignKey(Thing, on_delete=models.CASCADE, related_name="proceeding_links")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["proceeding", "thing"], name="uniq_proceeding_thing")]


class EventThing(models.Model):
    class Involvement(models.TextChoices):
        WHERE = "where_it_happened", "Where it happened"
        ABOUT = "about", "About"
        MOVED_FROM = "moved_from", "Moved from"
        MOVED_TO = "moved_to", "Moved to"
        MENTIONED = "mentioned", "Mentioned"

    event = models.ForeignKey("chronology.Event", on_delete=models.CASCADE, related_name="thing_links")
    thing = models.ForeignKey(Thing, on_delete=models.CASCADE, related_name="event_links")
    involvement = models.CharField(max_length=20, choices=Involvement.choices, default=Involvement.MENTIONED)
    note = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["event", "thing", "involvement"], name="uniq_event_thing_involvement")
        ]


class ThingMerge(models.Model):
    """Merging two records of the same thing, or undoing that (a second row; these rows are never edited)."""

    class Kind(models.TextChoices):
        MERGE = "merge", "Merged"
        UNDO = "undo", "Merge undone"

    kind = models.CharField(max_length=5, choices=Kind.choices, default=Kind.MERGE)
    kept = models.ForeignKey(Thing, on_delete=models.PROTECT, related_name="+")
    merged = models.ForeignKey(Thing, on_delete=models.PROTECT, related_name="+")
    undoes = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="undone_by")
    moved = models.JSONField(default=list, help_text="[[model label, pk, field]] rows moved to the kept record")
    left = models.JSONField(default=list, help_text="[[model label, pk, field, why]] rows that stayed")
    aliases_added = models.JSONField(default=list, help_text="Names added to the kept record's aliases")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: thing {self.merged_id} into {self.kept_id}"


def merged_thing_ids():
    """Subquery of the ids of things merged into another one (and not undone)."""
    return ThingMerge.objects.filter(kind=ThingMerge.Kind.MERGE, undone_by__isnull=True).values("merged_id")
