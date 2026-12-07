"""Sync groundwork (S0): replica identity, the identity map, and label counters/blocks.

Integer primary keys stay local to each database. Every synced row gets a replica-independent UUIDv7
in ``sync_identity``, written by PostgreSQL triggers (so bulk and raw-SQL inserts are covered too).
Human-visible labels that would collide between replicas (EV-0042, P3, INC-2 …) come from
``LabelCounter`` on the hub and from reserved ``LabelBlock`` ranges on a spoke.
See docs/architecture/sync-ids-and-labels.md.
"""

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now


class Replica(models.Model):
    """This installation (singleton, pk=1). Every install is a hub until it pairs with a server."""

    class Role(models.TextChoices):
        HUB = "hub", "Hub (server, or a standalone desktop)"
        SPOKE = "spoke", "Spoke (a desktop synced to a server)"

    uuid = models.UUIDField(unique=True)
    name = models.CharField(max_length=120, default="This installation")
    role = models.CharField(max_length=5, choices=Role.choices, default=Role.HUB)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.name} ({self.role}, {self.uuid})"


class SyncIdentity(models.Model):
    """Replica-independent identity of one row. Written by triggers, never by app code.

    A row with ``deleted_at`` set is the tombstone of a deleted row; its uuid is never reused.
    """

    table_name = models.CharField(max_length=63)
    row_pk = models.CharField(max_length=64)
    uuid = models.UUIDField(unique=True)
    origin_replica = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sync_identity"
        constraints = [
            # One live identity per row; tombstones of deleted rows are kept alongside.
            models.UniqueConstraint(
                fields=["table_name", "row_pk"], condition=Q(deleted_at__isnull=True), name="sync_identity_live_row"
            ),
        ]
        indexes = [models.Index(fields=["table_name", "row_pk"], name="sync_identity_row")]

    def __str__(self) -> str:
        return f"{self.table_name}:{self.row_pk} → {self.uuid}"


class LabelCounter(models.Model):
    """Hub-side next value of one label series, e.g. "evidence" or "analysis:<proceeding uuid>:P"."""

    series = models.CharField(max_length=120, unique=True)
    next_value = models.BigIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.series} → {self.next_value}"


class LabelBlock(models.Model):
    """A range of a label series reserved by the hub for one replica to use offline."""

    series = models.CharField(max_length=120)
    start = models.BigIntegerField()
    end = models.BigIntegerField()
    next_value = models.BigIntegerField(help_text="Next number the holding replica will use")
    replica = models.UUIDField(help_text="Replica that holds this block")
    reserved_at = models.DateTimeField(auto_now_add=True)
    exhausted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["series", "start"]
        indexes = [models.Index(fields=["series", "replica"], name="sync_labelblock_holder")]
        constraints = [models.CheckConstraint(condition=Q(end__gte=models.F("start")), name="sync_labelblock_range")]

    def __str__(self) -> str:
        return f"{self.series} {self.start}–{self.end} → {self.replica}"
