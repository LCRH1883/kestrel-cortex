"""Core records: app/database upgrades and local backup schedule/snapshots."""

from django.conf import settings
from django.db import models


class AppUpgrade(models.Model):
    """One run of ``manage.py upgrade`` that changed (or tried to change) the database or version."""

    class Status(models.TextChoices):
        OK = "ok", "Upgraded"
        FAILED = "failed", "Failed"
        RESTORED = "restored", "Failed and restored"
        SKIPPED = "skipped", "No database changes needed"

    from_version = models.CharField(max_length=40, blank=True)
    to_version = models.CharField(max_length=40)
    from_schema = models.CharField(max_length=40, blank=True)
    to_schema = models.CharField(max_length=40, blank=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices)
    steps = models.JSONField(default=list, blank=True)
    restore_point = models.CharField(max_length=500, blank=True)
    detail = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]

    def __str__(self) -> str:
        return f"{self.from_version or '?'} -> {self.to_version}: {self.status}"


class BackupSchedule(models.Model):
    """Singleton machine-local configuration for automatic scheduled backups."""

    class Frequency(models.TextChoices):
        EVERY_6_HOURS = "6h", "Every 6 hours"
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"

    enabled = models.BooleanField(default=False)
    frequency = models.CharField(
        max_length=16, choices=Frequency.choices, default=Frequency.DAILY
    )
    retention_count = models.PositiveSmallIntegerField(default=7)
    include_vault = models.BooleanField(default=True)
    backup_dir = models.CharField(max_length=500, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "core_backupschedule"

    @classmethod
    def load(cls) -> "BackupSchedule":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class BackupRecord(models.Model):
    """One local backup archive (PostgreSQL dump + optional vault blobs + manifest)."""

    class Trigger(models.TextChoices):
        MANUAL = "manual", "Manual"
        SCHEDULED = "scheduled", "Scheduled"
        BEFORE_ERASE = "before_erase", "Before erasing a case"

    class Status(models.TextChoices):
        OK = "ok", "Completed"
        FAILED = "failed", "Failed"

    stamp = models.CharField(max_length=32, unique=True)
    trigger = models.CharField(max_length=16, choices=Trigger.choices, default=Trigger.MANUAL)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OK)
    include_vault = models.BooleanField(default=True)
    size_bytes = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    filename = models.CharField(max_length=255, blank=True)
    directory = models.CharField(max_length=500, blank=True)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        db_table = "core_backuprecord"
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"backup-{self.stamp} ({self.status})"
