from django.db import models


class PendingErasure(models.Model):
    """A preserved file whose records are permanently deleted. The row goes once the bytes are gone too."""

    matter = models.UUIDField()
    sha256 = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["matter", "sha256"], name="osint_pending_erasure")]
