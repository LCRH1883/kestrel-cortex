"""Named sections of a private chat import: Confidential or Ignored.

A private import (``ChatReview``) keeps one mark per message in ``ChatReview.marks`` ({seq: status}). A section gives
a run of those marks a name, so it can be listed in the chat timeline list, found again and folded in the side-by-side
timeline. Sections never overlap: a message is in at most one. Confidential is privileged: it stays out of search, AI
and anything filed as evidence unless chosen explicitly. Ignored stays out the same way and is never filed.

Every setting, rename and removal, and every time Confidential messages are ticked into evidence, is written to
``ChatReviewSectionLog``, which is never edited. Both stay on this installation with the import (sync: LOCAL).

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models


class ChatReviewSection(models.Model):
    class Status(models.TextChoices):
        CONFIDENTIAL = "confidential", "Confidential"
        IGNORE = "ignore", "Ignored"

    review = models.ForeignKey("chats.ChatReview", on_delete=models.CASCADE, related_name="sections")
    name = models.CharField(max_length=200, blank=True, help_text="Blank: named by its status and dates")
    status = models.CharField(max_length=12, choices=Status.choices)
    ranges = models.JSONField(default=list, help_text="[[first_seq, last_seq], ...] of the messages in it")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["review", "id"]

    def seqs(self) -> set[int]:
        return {s for a, b in self.ranges for s in range(a, b + 1)}


class ChatReviewSectionLog(models.Model):
    """One setting, change, rename or removal of a section. Append-only."""

    class Action(models.TextChoices):
        SET = "set", "Section set"
        CHANGED = "changed", "Messages changed"
        RENAMED = "renamed", "Renamed"
        REMOVED = "removed", "Section removed"
        FILED = "filed", "Included in evidence by choice"

    review = models.ForeignKey("chats.ChatReview", on_delete=models.CASCADE, related_name="section_log")
    section_id_at = models.PositiveIntegerField(help_text="The section's id (kept after the section is removed)")
    action = models.CharField(max_length=8, choices=Action.choices)
    name = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=12)
    ranges = models.JSONField(default=list)
    evidence_label = models.CharField(max_length=64, blank=True, default="", db_default="",
                                      help_text="Filed: the evidence its ticked messages went into")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["review", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("ChatReviewSectionLog rows are append-only; record a new entry instead")
        super().save(*args, **kwargs)
