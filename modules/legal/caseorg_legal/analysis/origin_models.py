"""What the common-origin check worked out on this installation. Every row can be rebuilt from the readings.

Nothing here is a decision: a person's answer is a ``SourceOriginGroup`` (reviewed or independent), which syncs.
Rows hold positions and hashes, never evidence text.
"""

from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import F, Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun


class OriginPrint(models.Model):
    """Hashes of short word runs in one reading, used to find items that may share text."""

    version = models.OneToOneField(DocumentVersion, on_delete=models.CASCADE, related_name="+")
    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="+")
    rule = models.PositiveSmallIntegerField()
    own = ArrayField(models.BigIntegerField(), default=list, help_text="Runs in the item's own text")
    quoted = ArrayField(models.BigIntegerField(), default=list, help_text="Runs in earlier messages it quotes")
    ocr = models.BooleanField(default=False)

    class Meta:
        indexes = [GinIndex(fields=["own"], name="origin_print_own"),
                   GinIndex(fields=["quoted"], name="origin_print_quoted")]


class OriginCheck(models.Model):
    """One reading compared with the rest of one case. Missing or for an older reading = still to do."""

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="+")
    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="+")
    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="+")
    rule = models.PositiveSmallIntegerField()
    failed = models.BooleanField(default=False)
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["proceeding", "version"], name="uniq_origin_check")]


class OriginMatch(models.Model):
    """Shared text between two versions: a suggestion to review, never a finding."""

    class Kind(models.TextChoices):
        QUOTED = "quoted", "Quotes an earlier email"
        SIMILAR = "similar", "Shares most of its text"

    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    version = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="+",
                                help_text="The quoting message, or the first of two similar items")
    other = models.ForeignKey(DocumentVersion, on_delete=models.CASCADE, related_name="+",
                              help_text="The quoted email, or the second similar item")
    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="+")
    other_run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name="+")
    share = models.FloatField(help_text="Part of the quoted text, or of the first item, found in the other")
    other_share = models.FloatField()
    own_words = models.PositiveIntegerField(default=0, help_text="Words the first item has besides the shared text")
    passages = models.JSONField(default=list, help_text="[{a: [[block, start, end]], b: [...]}]; never text")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["proceeding", "version", "other"], name="uniq_origin_match"),
            models.CheckConstraint(condition=~Q(version=F("other")), name="origin_match_two_versions"),
        ]
