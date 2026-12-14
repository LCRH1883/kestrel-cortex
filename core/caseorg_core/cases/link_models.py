"""Links between cases that stay separate but share evidence (see links.py)."""

from django.db import models
from django.db.models import F, Q


class ProceedingLink(models.Model):
    """Two cases linked so the same evidence can be used in each, with read-only sight of the other's use.

    Stored once per pair, lower id first; it shows on both cases. Nothing about an item is shared through it:
    claims, arguments, chronology, tags and notes stay in the case where they were made.
    """

    class Kind(models.TextChoices):
        NOT_STATED = "", "Not stated"
        RELATED = "related", "Related action"
        COUNTERCLAIM = "counterclaim", "Counterclaim action"
        APPEAL = "appeal", "Appeal or review"
        SAME_FACTS = "same_facts", "Same facts"
        OTHER = "other", "Other"

    first = models.ForeignKey("cases.Proceeding", on_delete=models.PROTECT, related_name="links_as_first")
    second = models.ForeignKey("cases.Proceeding", on_delete=models.PROTECT, related_name="links_as_second")
    kind = models.CharField(max_length=15, choices=Kind.choices, blank=True, default="")
    note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["first", "second"], name="uniq_proceeding_link"),
            models.CheckConstraint(condition=Q(first__lt=F("second")), name="proceeding_link_ordered"),
        ]

    def other(self, proceeding_id: int) -> "models.Model":
        return self.second if self.first_id == proceeding_id else self.first

    def __str__(self) -> str:
        return f"Link {self.first_id}–{self.second_id}"
