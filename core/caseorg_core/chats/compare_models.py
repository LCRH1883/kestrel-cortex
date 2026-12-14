"""Saved comparisons of two chats, and the reviews of their rows (plan §9.1–9.2).

A ``ChatComparison`` is one run of the comparison engine on two chats of a case, kept as it was found: which reading
of each chat it used, the engine version, the settings and the result. Nothing on it changes after it is saved;
comparing again with other settings makes a new comparison and the earlier ones stay. Its rows
(``ChatComparisonRow``) point at the messages by their number in that reading and the sha256 of their original bytes,
so a saved comparison shows what was found even after a chat is read again.

Your own work on a row is a ``ChatMatchReview``: confirm the match, reject it, or match the message by hand to
another message on the other side. Reviews are only ever added; the newest review of a row is its current state.

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models

FROZEN = "{} rows are kept as saved; compare again or add a new review instead"


class _Frozen(models.Model):
    """Saved once: a second save or a delete of one row is refused (as ``TranslationReview`` does)."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError(FROZEN.format(type(self).__name__))
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError(FROZEN.format(type(self).__name__))


class ChatComparison(_Frozen):
    class OffsetFrom(models.TextChoices):
        ESTIMATE = "estimate", "The proposed offset"
        GIVEN = "given", "Set by hand"

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="chat_comparisons")
    source_a = models.ForeignKey("chats.ChatSource", on_delete=models.PROTECT, related_name="+")
    source_b = models.ForeignKey("chats.ChatSource", on_delete=models.PROTECT, related_name="+")
    run_a = models.ForeignKey("extraction.ExtractionRun", on_delete=models.PROTECT, related_name="+",
                              help_text="The reading of A that was compared")
    run_b = models.ForeignKey("extraction.ExtractionRun", on_delete=models.PROTECT, related_name="+",
                              help_text="The reading of B that was compared")
    engine_version = models.CharField(max_length=40)
    offset_seconds = models.IntegerField(help_text="B's clock minus A's, as used")
    tolerance_seconds = models.PositiveIntegerField()
    offset_from = models.CharField(max_length=8, choices=OffsetFrom.choices)
    estimate = models.JSONField(default=dict, help_text="The offset the engine proposed and its support")
    summary = models.JSONField(default=dict, help_text="Counts by status and runs of missing messages")
    sides = models.JSONField(default=dict, help_text="{a, b}: label, version, generation, file hash, coverage")
    row_count = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=500, blank=True, help_text="Why it was saved; written when saving")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["proceeding", "-created_at"], name="chat_cmp_case")]

    def __str__(self):
        return f"Comparison {self.pk}"


class ChatComparisonRow(_Frozen):
    comparison = models.ForeignKey(ChatComparison, on_delete=models.CASCADE, related_name="rows")
    position = models.PositiveIntegerField(help_text="0-based place of the row in the comparison")
    status = models.CharField(max_length=20)
    a_seq = models.PositiveIntegerField(null=True, blank=True)
    a_raw_sha256 = models.CharField(max_length=64, blank=True)
    b_seq = models.PositiveIntegerField(null=True, blank=True)
    b_raw_sha256 = models.CharField(max_length=64, blank=True)
    time_delta = models.IntegerField(null=True, blank=True, help_text="Seconds apart after the offset")
    similarity = models.FloatField(null=True, blank=True)
    diff = models.JSONField(null=True, blank=True, help_text="[[op, text]] word difference, when the text differs")

    class Meta:
        ordering = ["comparison", "position"]
        constraints = [models.UniqueConstraint(fields=["comparison", "position"], name="uniq_chat_cmp_row")]
        indexes = [models.Index(fields=["comparison", "status"], name="chat_cmp_row_status")]


class ChatMatchReview(_Frozen):
    class Decision(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Rejected"
        REMATCHED = "rematched", "Matched by hand"

    row = models.ForeignKey(ChatComparisonRow, on_delete=models.CASCADE, related_name="reviews")
    decision = models.CharField(max_length=10, choices=Decision.choices)
    target_side = models.CharField(max_length=1, blank=True, help_text="a or b: the side of the message matched to")
    target_seq = models.PositiveIntegerField(null=True, blank=True)
    target_raw_sha256 = models.CharField(max_length=64, blank=True)
    note = models.CharField(max_length=1000, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["row", "id"]
