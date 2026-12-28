"""A "not for court" mark on a run of messages inside a chat (plan C7d).

The mark is the user's own tag, like the one on a whole evidence item, but for some messages only. It never changes a
message and never hides anything from the user. Papers for the court and anything sent to a hosted AI leave the
marked messages out or are refused (``review.policy``); a local AI is unaffected.

A mark points at its messages three ways, so it is found again after the chat is read again:

- the anchor over the run (``services.anchors.message_anchor``), when the messages have text to cite;
- each message's number in the export at the time and the sha256 of its original bytes, as translations do;
- the byte range of the run in the chat file (with that file's sha256): whatever a later reading makes of those
  bytes is still marked.

Removing a mark keeps the row (``removed_at``); every setting and removal is also written to
``ChatPrivilegeMarkLog``, which is never edited.

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models


class ChatPrivilegeMark(models.Model):
    source = models.ForeignKey("chats.ChatSource", on_delete=models.PROTECT, related_name="privilege_marks")
    anchor = models.ForeignKey("citations.Anchor", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               help_text="The run as a cited passage; empty when no message in it has text")
    generation = models.PositiveIntegerField(help_text="The reading the run was chosen in")
    from_seq = models.PositiveIntegerField(help_text="First message's number in that reading")
    to_seq = models.PositiveIntegerField(help_text="Last message's number in that reading")
    messages = models.JSONField(default=list, help_text="[[seq, raw_sha256], ...] of every message in the run")
    member_sha256 = models.CharField(max_length=64, blank=True, help_text="sha256 of the chat file the bytes are in")
    byte_start = models.PositiveBigIntegerField(help_text="Offset of the run's first byte in the chat file")
    byte_end = models.PositiveBigIntegerField(help_text="Offset after its last byte (half-open)")
    reason = models.TextField(blank=True)
    name = models.CharField(max_length=200, blank=True, default="", db_default="",
                            help_text="Blank: named by its messages; shown in the chat timeline list")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")

    class Meta:
        ordering = ["source", "from_seq", "id"]
        indexes = [models.Index(fields=["source", "removed_at"], name="chat_mark_active")]

    def __str__(self):
        return f"Not for court: messages {self.from_seq}-{self.to_seq}"


class ChatPrivilegeMarkLog(models.Model):
    """One setting or removal of a mark: who, when and why. Append-only."""

    class Action(models.TextChoices):
        SET = "set", "Marked not for court"
        RENAMED = "renamed", "Renamed"
        REMOVED = "removed", "Mark removed"

    mark = models.ForeignKey(ChatPrivilegeMark, on_delete=models.PROTECT, related_name="log")
    action = models.CharField(max_length=8, choices=Action.choices)
    reason = models.TextField(blank=True)
    name = models.CharField(max_length=200, blank=True, default="", db_default="",
                            help_text="The mark's name after this entry")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["mark", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("ChatPrivilegeMarkLog rows are append-only; record a new entry instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("ChatPrivilegeMarkLog rows are append-only; record a new entry instead")
