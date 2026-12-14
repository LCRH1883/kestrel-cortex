"""Evidence drives: where a blob's bytes live when they are not in the main vault.

A drive is known by the id file written to it when it is added, never by its mount path
(``/Volumes/...`` and Windows drive letters change). Content never changes; only where it lives.
"""

from django.conf import settings
from django.db import models


class StorageVolume(models.Model):
    """An external drive (or any folder outside the main vault) that holds some blobs. Local to this machine."""

    class Status(models.TextChoices):
        ONLINE = "online", "Connected"
        OFFLINE = "offline", "Not connected"
        READ_ONLY = "read_only", "Connected, read-only"

    label = models.CharField(max_length=80, unique=True)
    volume_id = models.CharField(max_length=36, unique=True, help_text="Also written to the id file on the drive")
    mount_path = models.CharField(max_length=500, help_text="Folder where the drive was last seen")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ONLINE)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_verified_at = models.DateTimeField(null=True, blank=True)
    last_verified_ok = models.BooleanField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["label"]

    def __str__(self) -> str:
        return f"{self.label} ({self.status})"


class VolumeMoveJob(models.Model):
    """One request to move a selection of blobs to a drive or back to the main vault. A run log on this machine."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Stopped with problems"

    target = models.ForeignKey(
        StorageVolume, null=True, blank=True, on_delete=models.SET_NULL, related_name="move_jobs",
        help_text="Empty = the main vault, or a drive since removed from the list (see target_label)",
    )
    to_main = models.BooleanField(default=False, help_text="Back to the main vault")
    target_label = models.CharField(max_length=80)
    blob_ids = models.JSONField(default=list)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    total = models.PositiveIntegerField(default=0)
    done = models.PositiveIntegerField(default=0, help_text="Files handled so far; a restarted job continues here")
    moved = models.PositiveIntegerField(default=0)
    kept_old = models.PositiveIntegerField(default=0, help_text="Moved, but the old copy was kept")
    failed = models.PositiveIntegerField(default=0)
    detail = models.TextField(blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class BlobMove(models.Model):
    """One attempt to move one blob: who, when, from, to, sha256 and the result. Append-only.

    Locations are stored as text (label and volume id), not as links to drive rows: drives belong to
    one machine, this log is kept.
    """

    class Result(models.TextChoices):
        MOVED = "moved", "Moved"
        FAILED = "failed", "Not moved"
        RELEASED = "released", "Old copy removed later"

    class OldCopy(models.TextChoices):
        REMOVED = "removed", "Removed"
        KEPT = "kept", "Kept"
        NONE = "none", "Not applicable"

    blob = models.ForeignKey("documents.Blob", on_delete=models.PROTECT, related_name="moves")
    sha256 = models.CharField(max_length=64)
    size = models.BigIntegerField()
    from_label = models.CharField(max_length=80, help_text="Drive label, or 'Main vault'")
    from_volume_id = models.CharField(max_length=36, blank=True, help_text="Empty = main vault")
    to_label = models.CharField(max_length=80)
    to_volume_id = models.CharField(max_length=36, blank=True)
    result = models.CharField(max_length=10, choices=Result.choices)
    old_copy = models.CharField(max_length=10, choices=OldCopy.choices, default=OldCopy.NONE)
    detail = models.TextField(blank=True)
    job_id = models.PositiveIntegerField(null=True, blank=True, help_text="VolumeMoveJob id on the machine that ran it")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("BlobMove rows are append-only; a new move is a new row")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("BlobMove rows are append-only; a new move is a new row")
