"""Case scope: windows of time that narrow every chat of a case to what matters.

A window is **Included** or **Excluded**, from ``start`` (inclusive) to ``end`` (exclusive); either end may be open,
so a window can mean "before", "after" or "between". Each can be switched off without losing it. With any Included
window switched on, only time inside one is in scope; time inside a switched-on Excluded window is never in scope.

Out-of-scope messages fold into a labelled bar in the side-by-side timeline and stay out of chat search, search across
chats, case search (⌘K) and AI retrieval. They are never changed or deleted, and exports are not affected.

Times are instants (UTC). A chat's clock correction applies first; a private import's times, written without a zone,
are read as UTC, as in the timeline. Removing a window keeps the row (``removed_at``); every change is also written to
``ChatScopeLog``, which is never edited. Both are case data shared with the NAS (sync: MUTABLE / IMMUTABLE).

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models


class ChatScope(models.Model):
    class Mode(models.TextChoices):
        INCLUDE = "include", "Included"
        EXCLUDE = "exclude", "Excluded"

    proceeding = models.ForeignKey("cases.Proceeding", on_delete=models.CASCADE, related_name="chat_scopes")
    name = models.CharField(max_length=200, blank=True)
    mode = models.CharField(max_length=7, choices=Mode.choices)
    start = models.DateTimeField(null=True, blank=True, help_text="UTC, inclusive; empty = from the beginning")
    end = models.DateTimeField(null=True, blank=True, help_text="UTC, exclusive; empty = to the end")
    enabled = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")

    class Meta:
        ordering = ["proceeding", "start", "id"]
        indexes = [models.Index(fields=["proceeding", "removed_at"], name="chat_scope_active")]
        constraints = [
            models.CheckConstraint(condition=models.Q(start__isnull=False) | models.Q(end__isnull=False),
                                   name="chat_scope_has_a_bound"),
            models.CheckConstraint(condition=models.Q(start__isnull=True) | models.Q(end__isnull=True)
                                   | models.Q(start__lt=models.F("end")), name="chat_scope_start_before_end"),
        ]

    def __str__(self):
        return f"{self.get_mode_display()}: {self.name or self.pk}"


class ChatScopeLog(models.Model):
    """One change to a scope window, with the window as it was after it. Append-only."""

    class Action(models.TextChoices):
        ADDED = "added", "Added"
        CHANGED = "changed", "Changed"
        ON = "on", "Switched on"
        OFF = "off", "Switched off"
        REMOVED = "removed", "Removed"

    scope = models.ForeignKey(ChatScope, on_delete=models.PROTECT, related_name="log")
    action = models.CharField(max_length=7, choices=Action.choices)
    name = models.CharField(max_length=200, blank=True)
    mode = models.CharField(max_length=7)
    start = models.DateTimeField(null=True, blank=True)
    end = models.DateTimeField(null=True, blank=True)
    enabled = models.BooleanField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["scope", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("ChatScopeLog rows are append-only; record a new entry instead")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("ChatScopeLog rows are append-only; record a new entry instead")
