"""Sync groundwork (S0): replica identity, the identity map, and label counters/blocks.

Integer primary keys stay local to each database. Every synced row gets a replica-independent UUIDv7
in ``sync_identity``, written by PostgreSQL triggers (so bulk and raw-SQL inserts are covered too).
Human-visible labels that would collide between replicas (EV-0042, P3, INC-2 …) come from
``LabelCounter`` on the hub and from reserved ``LabelBlock`` ranges on a spoke.
S1/S2 add the change outbox (``SyncChange``, written by the same triggers), paired devices and
pairing codes on the hub, the spoke's pairing state (``SyncPeer``), per-case sync policy and
resumable blob uploads. S4 adds ``SyncConflict``: a desktop's push that met a concurrent edit on the hub.
All of these are local to one installation (sync/registry.py).
See docs/architecture/sync-ids-and-labels.md.
"""

import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Now
from django.utils import timezone


class Replica(models.Model):
    """This installation (singleton, pk=1). Every install is a hub until it pairs with a server."""

    class Role(models.TextChoices):
        HUB = "hub", "Hub (server, or a standalone desktop)"
        SPOKE = "spoke", "Spoke (a desktop synced to a server)"

    uuid = models.UUIDField(unique=True)
    name = models.CharField(max_length=120, default="This installation")
    role = models.CharField(max_length=5, choices=Role.choices, default=Role.HUB)
    instance_fingerprint = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text="Hash of the PostgreSQL system identifier and database oid this identity belongs to",
    )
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


class SyncIdentityAlias(models.Model):
    """A verified peer reference to an independently created row, retained across pages."""

    replica_uuid = models.UUIDField()
    remote_uuid = models.UUIDField()
    identity = models.ForeignKey(SyncIdentity, on_delete=models.CASCADE, related_name="peer_aliases")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["replica_uuid", "remote_uuid"], name="sync_peer_alias"),
        ]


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


# --------------------------------------------------------------------------- S1: change capture


class SyncChange(models.Model):
    """One captured insert/update/delete of a synced row (the outbox). Written by triggers, never edited.

    ``seq`` is the cursor a spoke pulls from. Rows applied by the sync itself are not captured
    (``identity.suppress_change_capture``), so incoming changes are never echoed back.
    """

    class Op(models.TextChoices):
        INSERT = "I", "Insert"
        UPDATE = "U", "Update"
        DELETE = "D", "Delete"

    seq = models.BigAutoField(primary_key=True)
    table_name = models.CharField(max_length=63)
    row_pk = models.CharField(max_length=64)
    row_uuid = models.UUIDField()
    op = models.CharField(max_length=1, choices=Op.choices)
    origin_replica = models.UUIDField(null=True, blank=True)
    changed_at = models.DateTimeField(db_default=Now())

    class Meta:
        ordering = ["seq"]
        indexes = [
            models.Index(fields=["table_name", "row_uuid"], name="sync_change_row"),
            models.Index(fields=["changed_at"], name="sync_change_time"),
        ]

    def __str__(self) -> str:
        return f"#{self.seq} {self.op} {self.table_name}:{self.row_pk}"


# --------------------------------------------------------------------------- S1: pairing (hub side)


def _sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SyncDevice(models.Model):
    """A desktop (spoke) paired with this hub. Its bearer token is stored only as a SHA-256 hash."""

    TOKEN_PREFIX = "cxs_"

    name = models.CharField(max_length=120)
    replica_uuid = models.UUIDField(unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sync_devices")
    token_prefix = models.CharField(max_length=16)
    token_hash = models.CharField(max_length=64, unique=True)
    last_cursor = models.BigIntegerField(default=0)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    app_version = models.CharField(
        max_length=20, blank=True, default="", db_default="",
        help_text="x.y.z the desktop last said it runs; empty: not known")
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.name} ({self.replica_uuid})"

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None and self.user.is_active and self.user.is_staff

    @classmethod
    @transaction.atomic
    def mint(cls, name: str, replica_uuid, user) -> tuple["SyncDevice", str]:
        """Pair (or re-pair) a replica. Returns the device and its raw token, which is never stored.

        Pairing again from the same replica replaces its token, so the old token stops working.
        """
        raw = f"{cls.TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        device, created = cls.objects.select_for_update().get_or_create(
            replica_uuid=replica_uuid,
            defaults={
                "name": name[:120],
                "user": user,
                "token_prefix": raw[:12],
                "token_hash": _sha256(raw),
                "revoked_at": None,
            },
        )
        if not created:
            # A fresh code can rotate the same owner's credentials but must
            # never transfer a desktop (including its offline data or uploads).
            if device.user_id != user.pk:
                raise PermissionError("This desktop already belongs to another account.")
            device.name = name[:120]
            device.token_prefix = raw[:12]
            device.token_hash = _sha256(raw)
            device.revoked_at = None
            device.save(update_fields=["name", "token_prefix", "token_hash", "revoked_at"])
        return device, raw

    @classmethod
    def authenticate(cls, raw_token: str) -> "SyncDevice | None":
        """The active device holding this token, or None."""
        if not raw_token or not raw_token.startswith(cls.TOKEN_PREFIX):
            return None
        digest = _sha256(raw_token)
        device = cls.objects.select_related("user").filter(token_hash=digest, revoked_at__isnull=True).first()
        if device is None or not device.is_active or not hmac.compare_digest(device.token_hash, digest):
            return None
        return device


class SyncPairingCode(models.Model):
    """A short-lived, one-time code a desktop types to pair with this hub (no password, no long token)."""

    ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I
    LENGTH = 12

    code_hash = models.CharField(max_length=64, unique=True)
    code_prefix = models.CharField(max_length=12)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    device_name = models.CharField(max_length=120, blank=True, default="")
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    @staticmethod
    def normalize(raw: str) -> str:
        return "".join(ch for ch in (raw or "").upper() if ch.isalnum())

    @classmethod
    def issue(cls, user, device_name: str = "", ttl_minutes: int = 15) -> tuple["SyncPairingCode", str]:
        """A new code, shown once as XXXX-XXXX-XXXX. Only its hash is stored."""
        plain = "".join(secrets.choice(cls.ALPHABET) for _ in range(cls.LENGTH))
        shown = "-".join(plain[i:i + 4] for i in range(0, cls.LENGTH, 4))
        code = cls.objects.create(
            code_hash=_sha256(plain),
            code_prefix=plain[:4],
            created_by=user,
            device_name=device_name[:120],
            expires_at=timezone.now() + timedelta(minutes=ttl_minutes),
        )
        return code, shown

    @classmethod
    def consume(cls, raw_code: str) -> "SyncPairingCode | None":
        """Use a code once. None when it is unknown, expired or already used (atomic: one winner)."""
        plain = cls.normalize(raw_code)
        if len(plain) != cls.LENGTH:
            return None
        digest = _sha256(plain)
        now = timezone.now()
        used = cls.objects.filter(code_hash=digest, used_at__isnull=True, expires_at__gt=now).update(used_at=now)
        if not used:
            return None
        return cls.objects.select_related("created_by").filter(
            code_hash=digest, created_by__is_active=True, created_by__is_staff=True,
        ).first()


# --------------------------------------------------------------------------- S1: pairing (spoke side)


class SyncPeer(models.Model):
    """The hub this desktop is paired with (singleton, pk=1). Its token never leaves this machine."""

    class Status(models.TextChoices):
        IDLE = "idle", "Not synced yet"
        SYNCING = "syncing", "Syncing"
        SYNCED = "synced", "Up to date"
        OFFLINE = "offline", "Server not reachable"
        PAUSED_UPDATE_DESKTOP = "paused_update_desktop", "Paused: update this desktop app"
        PAUSED_UPDATE_SERVER = "paused_update_server", "Paused: the server needs updating"
        PAUSED_PROTOCOL = "paused_protocol", "Paused: sync versions differ"
        ERROR = "error", "Error"
        REVOKED = "revoked", "Access removed by the server"
        SERVER_RESTORED = "server_restored", "Stopped: the server was restored from a backup"

    class FileMode(models.TextChoices):
        ALL = "all", "Download all files"
        ON_DEMAND = "on_demand", "Download files when opened"

    server_url = models.URLField(max_length=500)
    hub_replica_uuid = models.UUIDField()
    hub_name = models.CharField(max_length=120, blank=True, default="")
    hub_version = models.CharField(
        max_length=20, blank=True, default="", db_default="",
        help_text="x.y.z the server last said it runs; empty: not known")
    device_token = models.TextField(help_text="Bearer token for the hub. Never returned by the API.")
    token_prefix = models.CharField(max_length=16, blank=True, default="")
    last_cursor = models.BigIntegerField(default=0)
    last_pushed_cursor = models.BigIntegerField(
        default=0, help_text="This copy's own SyncChange.seq already sent to the hub (S4)")
    # Noticing a server restored from an older backup, and catching up with it afterwards (restored.py).
    hub_position = models.BigIntegerField(
        default=0, db_default=0, help_text="Highest hub SyncChange.seq this copy has seen; last_cursor can start again")
    hub_restore_id = models.CharField(
        max_length=64, null=True, blank=True, help_text="The newest restore of the hub this copy knows of; empty: none, null: never told")
    rejoin_base = models.BigIntegerField(
        null=True, blank=True, help_text="Set while catching up with a restored hub: up to here both histories agree")
    paused_at = models.DateTimeField(null=True, blank=True, help_text="A person paused sync then (pause.py)")
    paused_until = models.DateTimeField(null=True, blank=True, help_text="The pause ends by itself; empty: until resumed")
    paused_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.IDLE)
    status_detail = models.TextField(blank=True, default="")
    file_mode = models.CharField(max_length=16, choices=FileMode.choices, default=FileMode.ALL)
    sync_all_cases = models.BooleanField(default=True)
    selected_proceeding_uuids = models.JSONField(default=list, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    paired_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.hub_name or self.server_url} ({self.status})"


class SyncCasePolicy(models.Model):
    """What may leave this installation for one case, keyed by the case's sync uuid.

    ``allow_privileged_sync`` is off by default: items the user tagged "not for court" stay on this
    machine until it is turned on (decision B6). Sealed items never sync.
    """

    proceeding_uuid = models.UUIDField(unique=True)
    keep_local_only = models.BooleanField(default=False)
    allow_privileged_sync = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    def __str__(self) -> str:
        return f"policy {self.proceeding_uuid}"


# --------------------------------------------------------------------------- S2: blob uploads


class SyncBlobUpload(models.Model):
    """A resumable upload of one file from a device, verified by SHA-256 before entering the vault."""

    upload_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(SyncDevice, on_delete=models.CASCADE, related_name="blob_uploads")
    sha256 = models.CharField(max_length=64)
    expected_size = models.BigIntegerField()
    media_type = models.CharField(max_length=127, default="application/octet-stream")
    received_bytes = models.BigIntegerField(default=0)
    temp_filename = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"upload {self.upload_id} {self.sha256[:12]} {self.received_bytes}/{self.expected_size}"


# --------------------------------------------------------------------------- S4: push conflicts (hub side)


class SyncConflict(models.Model):
    """A desktop pushed an edit (or delete) of a row the hub had changed since that desktop last pulled.

    The hub kept its own row. Both versions are kept here (in their wire form, see ``rows.py``) until
    staff choose one in Settings → Sync.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for a decision"
        KEEP_SERVER = "keep_server", "Kept the server version"
        APPLY_DESKTOP = "apply_desktop", "Used the desktop version"
        MERGE = "merge", "Merged both versions"
        KEEP_BOTH = "keep_both", "Kept both versions"

    table_name = models.CharField(max_length=63)
    model_label = models.CharField(max_length=120)
    row_uuid = models.UUIDField(db_index=True)
    proceeding_uuid = models.UUIDField(null=True, blank=True)
    device = models.ForeignKey(SyncDevice, on_delete=models.SET_NULL, null=True, blank=True, related_name="conflicts")
    op = models.CharField(max_length=1, default="U", help_text="U (edit) or D (delete) sent by the desktop")
    server_fields = models.JSONField(default=dict, blank=True)
    desktop_fields = models.JSONField(default=dict, blank=True)
    changed_fields = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"conflict {self.model_label} {self.row_uuid} ({self.status})"
