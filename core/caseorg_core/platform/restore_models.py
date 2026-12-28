"""What a restore changed. Imported by ``platform.models``."""

from django.conf import settings
from django.db import models


class BackupRestore(models.Model):
    """One finished restore (``restore_plan``), written into the restored database. Its lists hold sync identities, never
    names or titles: whoever shows them looks each one up through the usual access rules."""

    at = models.DateTimeField(auto_now_add=True)
    backup_stamp = models.CharField(max_length=32, blank=True, help_text="The restored backup; blank: a file from elsewhere")
    backup_made_at = models.CharField(max_length=40, blank=True)
    safety_stamp = models.CharField(max_length=32, help_text="The backup made just before: restoring it undoes this")
    counts = models.JSONField(default=dict, help_text="What the restore changed, by kind of record")
    marks_lost = models.JSONField(
        default=list, help_text='[{"kind", "uuid"}]: not-for-court marks and seals that were set after the backup')
    erased_back = models.JSONField(
        default=list, help_text='[{"model", "uuid"}]: evidence and cases erased for good that came back')
    done_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self) -> str:
        return f"restore of {self.backup_stamp or 'a file'} at {self.at:%Y-%m-%d %H:%M}"
