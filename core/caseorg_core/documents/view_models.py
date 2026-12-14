"""Saved evidence views: a person's named search and filters for one case's evidence list.

A view stores a request (which evidence set, search text, filters, a group around one item), never items,
selections or permission. Opening it runs the normal evidence list under the scope in force at that moment.

Sync (``sync/registry.py``): the row is ``mutable`` and personal (``PERSONAL_FIELDS``: only the owner's devices
receive it, and a desktop's push always belongs to its paired user). Deleting sets ``deleted_at``
(``TOMBSTONE_FIELDS``): a deleted view stays deleted on every copy, whatever edit or import arrives later.
``client_key`` is the view's natural key with its owner and case, so the same view saved on two copies becomes one:
the server's row keeps its sync id and a desktop adopts it when it pulls (``PULL_ONLY_NATURAL_KEYS``).
"""

from django.conf import settings
from django.db import models

from caseorg_core.cases.models import Proceeding


class SavedEvidenceView(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="evidence_views")
    proceeding = models.ForeignKey(Proceeding, on_delete=models.CASCADE, related_name="evidence_views")
    name = models.CharField(max_length=80)
    definition = models.JSONField(default=dict, help_text="side, q, kind, flag, processing, linked, related")
    client_key = models.CharField(
        max_length=64, help_text="Same key, owner and case = the same view on every copy (import or retry)",
    )
    revision = models.PositiveIntegerField(default=1, help_text="Optimistic concurrency for edits on this copy")
    deleted_at = models.DateTimeField(null=True, blank=True, help_text="Deleted views stay deleted in sync")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["proceeding", "name", "id"]
        indexes = [models.Index(fields=["owner", "proceeding", "client_key"], name="documents_view_key_idx")]

    def __str__(self) -> str:
        return self.name
