"""Excerpts for court: ranges of transcript lines a side will read in, tied to the claims they prove.

Ours are made and edited here. Excerpts brought in from a CSV (usually the other side's list) are ``imported``
and read-only: they can be deleted and imported again, never edited.
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.transcripts.models import Transcript


class Excerpt(models.Model):
    class Side(models.TextChoices):
        OURS = "ours", "Ours"
        THEIRS = "theirs", "Theirs"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.PROTECT, related_name="transcript_excerpts")
    transcript = models.ForeignKey(Transcript, on_delete=models.PROTECT, related_name="excerpts")
    from_page = models.PositiveIntegerField()
    from_line = models.PositiveSmallIntegerField()
    to_page = models.PositiveIntegerField()
    to_line = models.PositiveSmallIntegerField()
    side = models.CharField(max_length=6, choices=Side.choices, default=Side.OURS)
    note = models.TextField(blank=True)
    imported = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["transcript", "from_page", "from_line", "id"]

    def __str__(self) -> str:
        return f"{self.transcript_id} {self.from_page}:{self.from_line}–{self.to_page}:{self.to_line}"


class ExcerptIssue(models.Model):
    excerpt = models.ForeignKey(Excerpt, on_delete=models.CASCADE, related_name="issues")
    claim = models.ForeignKey(ClaimIssue, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["excerpt", "claim__order", "claim__local_id"]
        constraints = [models.UniqueConstraint(fields=["excerpt", "claim"], name="uniq_excerpt_issue")]
