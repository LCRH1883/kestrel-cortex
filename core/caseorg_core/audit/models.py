"""The activity (audit) log: one append-only row per thing someone did.

Rows are written by ``audit.record`` and never edited or deleted: ``save`` refuses an update, ``delete`` refuses,
and a database trigger (migration 0002) refuses UPDATE and DELETE from any client. Kept forever.

``actor`` and ``proceeding`` are plain references without a database constraint, so removing a user or a demo case
never has to touch (and so never fails on) its history; ``actor_label`` and ``proceeding_code`` keep the names as
they were. ``detail`` holds labels and ids only, never evidence text or secrets.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

APPEND_ONLY = "Activity log rows are append-only; they are never edited or deleted"


class AuditQuerySet(models.QuerySet):
    """Bulk ``update``/``delete`` would skip the model's guards; refuse them here too."""

    def update(self, **kwargs):
        raise ValueError(APPEND_ONLY)

    def delete(self):
        raise ValueError(APPEND_ONLY)


class AuditEvent(models.Model):
    at = models.DateTimeField(default=timezone.now, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="+",
    )
    actor_label = models.CharField(max_length=150, blank=True, default="")
    action = models.CharField(max_length=60, db_index=True)
    target_type = models.CharField(max_length=60, blank=True, default="")
    target_id = models.CharField(max_length=64, blank=True, default="")
    target_label = models.CharField(max_length=255, blank=True, default="")
    proceeding = models.ForeignKey(
        "cases.Proceeding", null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="+",
    )
    proceeding_code = models.CharField(max_length=64, blank=True, default="")
    detail = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True, default="")

    objects = AuditQuerySet.as_manager()

    class Meta:
        ordering = ["-at", "-id"]
        indexes = [
            models.Index(fields=["proceeding", "at"], name="audit_proceeding_at"),
            models.Index(fields=["actor", "at"], name="audit_actor_at"),
        ]

    def __str__(self) -> str:
        return f"{self.at:%Y-%m-%d %H:%M} {self.actor_label or '-'} {self.action}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError(APPEND_ONLY)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError(APPEND_ONLY)
