"""The desktop side of sync: pair with a server, send this copy's changes (S4), pull the server's (S3), disconnect.

- ``pair_with_hub`` exchanges a one-time pairing code for a device token and makes this copy a spoke.
- ``sync_once`` (Sync now, ``manage.py sync_pull``, the background task) says hello, then **pushes** this
  copy's own changes, then **pulls** the server's, then makes sure a block of evidence labels is held.
  Pushing first means an edit made offline reaches the server, and is compared with the server's own
  edits there, before the pull brings the server's version down.
- ``push_once`` says hello and pushes only: batches of this copy's outbox after
  ``SyncPeer.last_pushed_cursor`` (``serializer.export_local_changes``, filtered by the same rules as a
  pull), uploading each batch's files first (``push_missing_blobs``), then ``POST /api/sync/v1/push``.
  Conflicts, refused rows and integrity alarms are reported by the server and returned.
- ``pull_once`` says hello and pulls only: change batches after ``SyncPeer.last_cursor``, the files of
  each batch first (when "Download all files" is on), applied by ``applier.apply_batch``. It then makes
  sure this copy holds a block of evidence labels so new evidence can be numbered offline.
- ``rejoin_hub`` catches up with a server that was restored from an older backup. Until a person asks for that, such
  a server stops every sync before anything is sent or received (``restored.py``).
- A person can pause sync (``pause.py``): then nothing here talks to the server until it is resumed or the pause ends.
- ``disconnect_from_hub`` forgets the server. Everything already on this computer stays.

Nothing here raises to the caller for ordinary trouble: the result and ``SyncPeer.status`` say what happened.
"""

from __future__ import annotations

import logging
import os
import uuid as uuid_mod
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.db.models import CharField, Exists, OuterRef
from django.db.models.functions import Cast
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents import vault
from caseorg_core.documents.models import Blob
from caseorg_core.platform import files, version

from . import applier, blobs, clone, compat, hooks, identity, pause, restored, serializer
from .identity import current_replica
from .models import LabelBlock, Replica, SyncChange, SyncIdentity, SyncPeer
from .transport import HttpTransport, Offline, SyncError, normalize_server_url, upload_blob

log = logging.getLogger(__name__)

API = "/api/sync/v1"
LABEL_BLOCK_SIZE = 50
LABEL_LOW_WATER = 10  # reserve the next block while this many numbers are still left, so numbers stay plain
SYNC_LOCK_KEY = 0x5C0_5717C  # Postgres advisory lock: one sync at a time (background or Sync now)
PUSH_BATCH = 200
NO_CASES = "00000000-0000-0000-0000-000000000000"  # "none of the cases" when the desktop chose no case

PAUSED = {
    "update_desktop": SyncPeer.Status.PAUSED_UPDATE_DESKTOP,
    "update_server": SyncPeer.Status.PAUSED_UPDATE_SERVER,
}
REVOKED_DETAIL = "The server removed this computer's access. Pair it again to keep syncing."


def _url(base: str, path: str, query: dict | None = None) -> str:
    return f"{base}{API}/{path}" + (f"?{urlencode(query)}" if query else "")


def _owner(user):
    if user is not None:
        return user
    return get_user_model()._default_manager.filter(is_active=True, is_superuser=True).order_by("pk").first()


# --------------------------------------------------------------------------- pairing


def _own_record(replica: Replica, action: str) -> dict | None:
    """The detail of this copy's own latest pairing or disconnecting entry (never one received by sync)."""
    local = SyncIdentity.objects.filter(
        table_name=AuditEvent._meta.db_table, row_pk=Cast(OuterRef("pk"), CharField()),
        origin_replica=replica.uuid, deleted_at__isnull=True,
    )
    return AuditEvent.objects.filter(Exists(local), action=action, target_type="sync_peer").order_by("-pk").values_list(
        "detail", flat=True).first()


def _before_disconnect(replica: Replica) -> dict:
    """What this copy knew of its server when it was disconnected, so pairing again cannot hide a restored server."""
    left = _own_record(replica, actions.SYNC_DISCONNECTED) or {}
    number = {k: left[k] for k in ("position", "cursor", "rejoin_base") if type(left.get(k)) is int}
    known = left.get("restore_id")
    return {"hub_position": number.get("position", number.get("cursor", 0)),
            "hub_restore_id": known if isinstance(known, str) else None,
            "rejoin_base": number.get("rejoin_base")}


def _bound_hub(replica: Replica):
    """Disconnect removes credentials but leaves the site's data on this desktop.

    Only the local replica's own append-only pairing records count. Audit rows
    received from another desktop must never choose a server for this one.
    """
    peer = SyncPeer.objects.filter(pk=1).first()
    if peer:
        return peer.hub_replica_uuid
    last = _own_record(replica, actions.SYNC_DEVICE_PAIRED)
    if last is None:
        return None
    try:
        return uuid_mod.UUID(str(last["hub_replica_uuid"]))
    except (ValueError, TypeError, KeyError):
        raise SyncError("Cannot verify this installation's previous server. Check the pairing history.") from None


def pair_with_hub(server_url: str, pairing_code: str, device_name: str, user, *, transport=None) -> SyncPeer:
    """Pair this computer with a server. Raises SyncError (plain language) when it cannot."""
    base = normalize_server_url(server_url)
    transport = transport or HttpTransport()
    clone.check_copied_database()
    replica = current_replica()
    expected = _bound_hub(replica)
    status, body = transport.request_json("POST", _url(base, "pair"), body={
        **({"expected_hub_uuid": str(expected)} if expected else {}),
        "pairing_code": pairing_code,
        "replica_uuid": str(replica.uuid),
        "device_name": (device_name or "").strip() or replica.name,
    })
    if status != 201 or not body.get("device_token"):
        raise SyncError(body.get("detail") or f"The server refused pairing (answer {status}).")
    try:
        hub_uuid = uuid_mod.UUID(str(body["hub_replica_uuid"]))
    except (ValueError, TypeError, KeyError):
        raise SyncError("The server did not provide a valid site identity.") from None
    with transaction.atomic():
        # Recheck after the network call, including servers that ignore the hint.
        replica = Replica.objects.defer("instance_fingerprint").select_for_update().get(pk=1)
        bound = _bound_hub(replica)
        if hub_uuid == replica.uuid or (bound and bound != hub_uuid):
            raise SyncError("This desktop already holds data from another site. Use a fresh installation.")
        previous = SyncPeer.objects.filter(pk=1).first()
        same_hub = previous is not None and previous.hub_replica_uuid == hub_uuid
        peer, _ = SyncPeer.objects.update_or_create(pk=1, defaults={
            "server_url": base,
            "hub_replica_uuid": hub_uuid,
            "hub_name": str(body.get("hub_name") or "")[:120],
            "hub_version": "",  # the first hello tells
            "device_token": body["device_token"],
            "token_prefix": str(body.get("token_prefix") or "")[:16],
            "last_cursor": previous.last_cursor if same_hub else 0,
            "last_pushed_cursor": previous.last_pushed_cursor if same_hub else 0,
            "status": SyncPeer.Status.IDLE,
            "status_detail": "",
            **pause.NOT_PAUSED,  # pairing is asking to sync
            **(_before_disconnect(replica) if previous is None and bound else {}),
        })
        Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
        if not same_hub:
            identity.seed_outbox(replica.uuid)  # cases made before change capture go up too
        event = audit.record(
            user, actions.SYNC_DEVICE_PAIRED, target=("sync_peer", peer.pk, peer.hub_name or base),
            detail={"server_url": base, "hub_replica_uuid": str(hub_uuid), "token_prefix": peer.token_prefix},
        )
        if event is None:
            raise SyncError("Could not save this desktop's pairing history. Check the local database.")
    return peer


def disconnect_from_hub(user) -> None:
    """Forget the server; this copy becomes standalone again. Local cases and files are kept."""
    with transaction.atomic():
        peer = SyncPeer.objects.filter(pk=1).first()
        SyncPeer.objects.filter(pk=1).delete()
        Replica.objects.filter(pk=1).update(role=Replica.Role.HUB)
        if peer is not None:
            audit.record(user, actions.SYNC_DISCONNECTED, target=("sync_peer", 1, peer.hub_name or peer.server_url),
                         detail={"server_url": peer.server_url, "cursor": peer.last_cursor,
                                 "push_cursor": peer.last_pushed_cursor,
                                 "position": max(peer.hub_position, peer.last_cursor),
                                 "restore_id": peer.hub_restore_id, "rejoin_base": peer.rejoin_base})


# --------------------------------------------------------------------------- files


def _copy_verified_blob(src: Path, dst: Path, sha: str) -> None:
    tmp = vault.tmp_dir() / f"sync-copy-{uuid_mod.uuid4().hex}.part"
    try:
        with open(src, "rb") as fin, open(tmp, "wb") as fout:
            while chunk := fin.read(vault.CHUNK):
                fout.write(chunk)
            fout.flush()
            os.fsync(fout.fileno())
        if vault.sha256_of(tmp) != sha:
            raise SyncError("A file arrived damaged (its SHA-256 did not match). Sync again.")
        if dst.exists():
            if vault.sha256_of(dst) == sha:
                return
            raise SyncError(f"A different file is already stored as {sha[:12]}…; it was not overwritten.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        files.store(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _existing_verified_path(sha: str) -> Path | None:
    for candidate in (
        settings.VAULT_DIR / vault.blob_relative_path(sha),
        settings.VAULT_DIR / vault.legacy_blob_relative_path(sha),
    ):
        if candidate.exists() and vault.sha256_of(candidate) == sha:
            return candidate
    for b in Blob.objects.filter(sha256=sha):
        try:
            p = b.path
            if p.exists() and vault.sha256_of(p) == sha:
                return p
        except Exception:  # noqa: BLE001 - offline drive
            continue
    return None


def fetch_missing_blobs(
    peer: SyncPeer,
    hashes: list[str],
    *,
    transport=None,
    relative_paths: dict[str, list[str]] | None = None,
) -> int:
    """Download the files this copy lacks into each case's vault, verified by SHA-256. Returns how many arrived.

    Bytes go to ``vault.tmp_dir()`` first and are moved to the target path (``cases/<key>/blobs/...``,
    ``inbox/blobs/...``, or legacy ``blobs/...``; mode 0444) only when their hash matches. A stored file is
    never overwritten. The Blob rows come with the change batch. Raises SyncError when a file arrives damaged.
    """
    transport = transport or HttpTransport()
    wanted = [h for h in dict.fromkeys(hashes) if blobs.is_sha256(h)]
    fetched = 0
    for sha in wanted:
        raw_rels = (relative_paths or {}).get(sha) or []
        targets = [r for r in dict.fromkeys(raw_rels) if blobs.safe_relative_path(r, sha)]
        if not targets:
            targets = [vault.blob_relative_path(sha)]
        local_src: Path | None = None
        for rel in targets:
            final = settings.VAULT_DIR / rel
            if final.exists():
                if vault.sha256_of(final) == sha:
                    local_src = final
                    continue
                raise SyncError(f"A different file is already stored as {sha[:12]}…; it was not overwritten.")
            if local_src is None:
                local_src = _existing_verified_path(sha)
            if local_src is not None:
                _copy_verified_blob(local_src, final, sha)
                continue
            tmp = vault.tmp_dir() / f"sync-{uuid_mod.uuid4().hex}.part"
            try:
                with open(tmp, "xb") as out:
                    query = {"path": rel} if rel.startswith("cases/") else None
                    status = transport.download(
                        _url(peer.server_url, f"blobs/{sha}", query), token=peer.device_token, out=out
                    )
                    out.flush()
                    os.fsync(out.fileno())
                if status != 200:
                    continue  # held back or offline on the server: the row still syncs, the file comes later
                if vault.sha256_of(tmp) != sha:
                    raise SyncError("A file arrived damaged (its SHA-256 did not match). Sync again.")
                if final.exists():
                    raise SyncError(f"A different file is already stored as {sha[:12]}…; it was not overwritten.")
                final.parent.mkdir(parents=True, exist_ok=True)
                files.store(tmp, final)
                local_src = final
                fetched += 1
            finally:
                tmp.unlink(missing_ok=True)
    return fetched


# --------------------------------------------------------------------------- pulling


def _stop(peer: SyncPeer, status: str, detail: str = "") -> dict:
    peer.status = status
    peer.status_detail = detail
    peer.save(update_fields=["status", "status_detail"])
    return {"status": status, "detail": detail}


def _remember_version(peer: SyncPeer, body: dict) -> None:
    """Also when the server refuses to sync: that is when knowing its version helps most."""
    hub_version = compat.plain_version(str(body.get("server_version") or ""))
    if body.get("replica_uuid") == str(peer.hub_replica_uuid) and hub_version != peer.hub_version:
        peer.hub_version = hub_version
        peer.save(update_fields=["hub_version"])


def _ask_hello(peer: SyncPeer, transport) -> tuple[dict, dict | None]:
    """The server's answer to the handshake, plus a stop result if it failed."""
    try:
        status, body = transport.request_json("POST", _url(peer.server_url, "hello"), token=peer.device_token, body={
            "sync_protocol": version.SYNC_PROTOCOL,
            "schema_fingerprint": version.schema_state()["fingerprint"],
            "app_version": version.APP_VERSION,
            "replica_uuid": str(current_replica().uuid),
        })
    except Offline as exc:
        return {}, _stop(peer, SyncPeer.Status.OFFLINE, str(exc))
    if status == 401:
        return {}, _stop(peer, SyncPeer.Status.REVOKED, REVOKED_DETAIL)
    if status != 200:
        return {}, _stop(peer, SyncPeer.Status.ERROR, body.get("detail") or f"The server answered {status}.")
    _remember_version(peer, body)
    if not body.get("ok"):
        state = PAUSED.get(body.get("status"), SyncPeer.Status.PAUSED_PROTOCOL)
        return {}, _stop(peer, state, body.get("detail") or "")
    if body.get("replica_uuid") != str(peer.hub_replica_uuid):
        return {}, _stop(peer, SyncPeer.Status.ERROR, "The server identity has changed. Sync stopped before sending data.")
    if body.get("replica_name"):
        peer.hub_name = str(body["replica_name"])[:120]
    return body, None


def _hello(peer: SyncPeer, transport) -> tuple[set[str], dict | None]:
    """Server capabilities for this sync only, plus a stop result if this copy must not sync now."""
    body, stopped = _ask_hello(peer, transport)
    if stopped is not None:
        return set(), stopped
    if restored.check(peer, body):
        return set(), _stop(peer, SyncPeer.Status.SERVER_RESTORED, restored.DETAIL)
    advertised = body.get("sync_capabilities")
    supported = {key for key in advertised if isinstance(key, str)} if isinstance(advertised, list) else set()
    return supported, None


def _case_filter(peer: SyncPeer) -> dict:
    if peer.sync_all_cases:
        return {}
    chosen = [str(u) for u in peer.selected_proceeding_uuids or []]
    return {"proceedings": ",".join(chosen) or NO_CASES}


def _ensure_label_block(peer: SyncPeer, transport) -> bool:
    """Reserve numbers from the server for every numbered kind (evidence, court documents, correspondence…) this copy
    holds none of. True when a block was added."""
    from caseorg_core.documents import numbering

    me = current_replica().uuid
    added = False
    for area in numbering.areas():
        series = numbering.series_for(area.slug)
        if _numbers_left(series, me) >= LABEL_LOW_WATER:
            continue
        status, body = transport.request_json("POST", _url(peer.server_url, "labels/reserve"), token=peer.device_token,
                                              body={"series": series, "size": LABEL_BLOCK_SIZE})
        if status != 200:
            raise SyncError(body.get("detail") or "The server did not hand out file numbers.")
        LabelBlock.objects.create(series=series, start=body["start"], end=body["end"],
                                  next_value=body.get("next_value", body["start"]), replica=me)
        added = True
    return added


def _numbers_left(series: str, replica_uuid) -> int:
    left = 0
    for start, end, next_value in LabelBlock.objects.filter(
        series=series, replica=replica_uuid, exhausted_at__isnull=True,
    ).values_list("start", "end", "next_value"):
        left += max(0, end - max(next_value, start) + 1)
    return left


class _Revoked(Exception):
    """The server answered 401 during a sync."""


class _Paused(Exception):
    """Someone paused sync while it was running; what was already sent or saved stays."""


class _UpdateRequired(Exception):
    """The next page needs a receiver that can preserve every record."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _new_totals() -> dict:
    return {"applied": 0, "skipped": 0, "held": 0, "blobs": 0, "integrity_alarms": [], "errors": [],
            "pushed": 0, "push_skipped": 0, "blobs_uploaded": 0, "conflicts": [],
            "push_integrity_alarms": [], "push_errors": [], "bookkeeping": 0, "not_returned": 0}


def push_missing_blobs(peer: SyncPeer, hashes: list[str], *, transport=None) -> int:
    """Upload the files the server lacks from this copy's vault. Returns how many were sent.

    A file this copy does not hold (e.g. on an evidence drive that is not plugged in) is not sent; the
    server then refuses its row and says so. Raises SyncError when an upload is refused.
    """
    transport = transport or HttpTransport()
    wanted = [h for h in dict.fromkeys(hashes) if blobs.is_sha256(h)]
    if not wanted:
        return 0
    status, body = transport.request_json("POST", _url(peer.server_url, "blobs/missing"), token=peer.device_token,
                                          body={"hashes": wanted})
    if status == 401:
        raise _Revoked()
    if status != 200:
        raise SyncError(body.get("detail") or f"The server answered {status}.")
    sent = 0
    uploaded_hashes: set[str] = set()
    for blob in Blob.objects.filter(sha256__in=body.get("missing") or []):
        if blob.sha256 in uploaded_hashes:
            continue
        try:
            path = blob.path
            if not path.exists():
                continue
        except Exception:  # noqa: BLE001 - an offline evidence drive
            continue
        if upload_blob(transport, f"{peer.server_url}{API}", blob.sha256, path,
                       blob.media_type or "application/octet-stream", peer.device_token):
            uploaded_hashes.add(blob.sha256)
            sent += 1
    return sent


def _requeue_refused(refused: list[dict], through: int) -> None:
    """Re-append refused rows to the local outbox so the next sync retries them without blocking newer rows."""
    if not refused:
        return
    seqs = [int(err["seq"]) for err in refused if isinstance(err, dict) and err.get("seq") is not None
            and err.get("code") != compat.RECORD_NOT_SYNCABLE]
    if not seqs:
        return
    pending = SyncChange.objects.filter(
        seq__gt=through, table_name=OuterRef("table_name"), row_uuid=OuterRef("row_uuid"),
    )
    refused_events = SyncChange.objects.filter(seq__in=seqs).filter(~Exists(pending)).order_by("seq")
    to_create = [
        SyncChange(table_name=ev.table_name, row_pk=ev.row_pk, row_uuid=ev.row_uuid,
                   op=ev.op, origin_replica=ev.origin_replica)
        for ev in refused_events
    ]
    if to_create:
        SyncChange.objects.bulk_create(to_create)


def _push(peer: SyncPeer, transport, owner, totals: dict, max_batches: int, supported: set[str]) -> bool:
    """Push this copy's own changes. True when everything up to the start of this pass was sent."""
    subset = None if peer.sync_all_cases else {str(u) for u in peer.selected_proceeding_uuids or []} or {NO_CASES}
    stop_seq = serializer.latest_cursor()
    for _ in range(max_batches):
        if pause.active():
            raise _Paused()
        batch = serializer.export_local_changes(owner, since=peer.last_pushed_cursor, limit=PUSH_BATCH,
                                                proceeding_uuids=subset, until=stop_seq)
        refused_errors = []
        if batch["changes"]:
            if not hooks.supports_batch(batch["changes"], supported):
                raise _UpdateRequired(SyncPeer.Status.PAUSED_UPDATE_SERVER,
                                      compat.UPDATE_SERVER_FOR_RECORDS)
            totals["blobs_uploaded"] += push_missing_blobs(peer, batch["blob_hashes"], transport=transport)
            status, body = transport.request_json("POST", _url(peer.server_url, "push"), token=peer.device_token,
                                                  body={"last_pulled_cursor": max(peer.last_cursor,
                                                                                  peer.rejoin_base or 0),
                                                        "changes": batch["changes"]})
            if status == 401:
                raise _Revoked()
            if status == 409 and body.get("code") == compat.UPDATE_SERVER:
                raise _UpdateRequired(SyncPeer.Status.PAUSED_UPDATE_SERVER,
                                      body.get("detail") or compat.UPDATE_SERVER_FOR_RECORDS)
            if status != 200:
                raise SyncError(body.get("detail") or f"The server did not accept this computer's changes ({status}).")
            sent = {item["seq"] for item in batch["changes"]}
            failures = [*(body.get("errors") or []), *(body.get("integrity_alarms") or [])]
            if (type(body.get("applied")) is not int or not 0 <= body["applied"] <= len(sent)
                    or any(not isinstance(item, dict) or item.get("seq") not in sent for item in failures)):
                raise SyncError("The server did not confirm this batch. Sync again to retry.")
            # Older servers used one untyped refusal for unknown and permanently excluded tables.
            if any(not item.get("code") and item.get("detail") == compat.LEGACY_RECORD_REFUSAL
                   for item in failures):
                raise _UpdateRequired(SyncPeer.Status.PAUSED_UPDATE_SERVER, compat.UPDATE_SERVER_FOR_RECORDS)
            totals["pushed"] += body["applied"]
            totals["bookkeeping"] += int(body.get("bookkeeping") or 0)
            totals["push_skipped"] += int(body.get("skipped") or 0)
            totals["conflicts"] += body.get("conflicts") or []
            totals["push_integrity_alarms"] += body.get("integrity_alarms") or []
            # A server record offered back to a restored server and refused (held back there) is not asked again.
            offers = restored.offered(peer, sent)
            batch_errors = [e for e in body.get("errors") or [] if e["seq"] not in offers]
            totals["push_errors"] += batch_errors
            totals["not_returned"] += len(body.get("errors") or []) - len(batch_errors)
            refused_errors = [e for e in failures if e["seq"] not in offers]
            if type(body.get("latest_cursor")) is int:
                peer.hub_position = max(peer.hub_position, body["latest_cursor"])
        if batch["next_cursor"] > peer.last_pushed_cursor:
            # The high-water mark for this pass excludes the appended retries.
            # Commit a page's acknowledgement and retries together.
            with transaction.atomic():
                _requeue_refused(refused_errors, batch["next_cursor"])
                peer.last_pushed_cursor = batch["next_cursor"]
                peer.save(update_fields=["last_pushed_cursor", "hub_position"])
        if not batch["has_more"]:
            return True
    return False


def _pull(peer: SyncPeer, transport, owner, totals: dict, max_batches: int) -> bool:
    """Pull the server's changes. True when nothing more is waiting."""
    with transaction.atomic():
        # A hub delete that waited for this copy's own offline work applies once that work is gone.
        applier.retry_deferred_deletes()
    for replay in hooks.pull_replays():
        # Changes a product held aside on an earlier pull (each replay uses its own transactions).
        try:
            replay(owner)
        except Exception:  # noqa: BLE001 - a held change waits for the next pull; the pull itself goes on
            log.exception("pull replay %s failed", getattr(replay, "__name__", replay))
    for _ in range(max_batches):
        if pause.active():
            raise _Paused()
        query = {"since": peer.last_cursor, "capabilities": ",".join(hooks.capabilities()), **_case_filter(peer),
                 **({"own": "1"} if peer.rejoin_base is not None else {})}
        status, batch = transport.request_json("GET", _url(peer.server_url, "changes", query),
                                               token=peer.device_token)
        if status == 401:
            raise _Revoked()
        if status == 409 and batch.get("code") == compat.UPDATE_DESKTOP:
            raise _UpdateRequired(SyncPeer.Status.PAUSED_UPDATE_DESKTOP,
                                  batch.get("detail") or "Update this device to receive the next batch.")
        if status != 200:
            raise SyncError(batch.get("detail") or f"The server answered {status}.")
        if (not isinstance(batch.get("changes"), list) or type(batch.get("has_more")) is not bool
                or type(batch.get("next_cursor")) is not int or batch["next_cursor"] < peer.last_cursor
                or (batch["has_more"] and batch["next_cursor"] == peer.last_cursor)):
            raise SyncError("The server returned an incomplete page. Sync again to retry.")
        if peer.rejoin_base is not None and restored.edited_since_sent(peer, batch["changes"]):
            return False  # edited here a moment ago: that goes up first, then this page is asked for again
        if peer.file_mode == SyncPeer.FileMode.ALL and batch.get("blob_hashes"):
            rel_paths: dict[str, list[str]] = {}
            for ch in batch.get("changes") or []:
                if ch.get("table") == "documents_blob":
                    f = ch.get("fields") or {}
                    sha, rel = f.get("sha256"), f.get("relative_path")
                    if isinstance(sha, str) and isinstance(rel, str):
                        rel_paths.setdefault(sha, []).append(rel)
            totals["blobs"] += fetch_missing_blobs(
                peer, batch["blob_hashes"], transport=transport, relative_paths=rel_paths
            )
        with transaction.atomic():
            summary = applier.apply_batch(batch.get("changes") or [], default_user=owner,
                                          pushed_through=peer.last_pushed_cursor, replica=peer.hub_replica_uuid)
            if not (summary["errors"] or summary["integrity_alarms"]):
                peer.last_cursor = max(peer.last_cursor, int(batch.get("next_cursor") or 0))
                peer.hub_position = max(peer.hub_position, peer.last_cursor)
                if not batch["has_more"]:
                    peer.rejoin_base = None  # everything was read again: in step with the restored server
                peer.save(update_fields=["last_cursor", "hub_position", "rejoin_base"])
        for key in ("applied", "skipped", "held", "bookkeeping"):
            totals[key] += summary.get(key, 0)
        totals["integrity_alarms"] += summary["integrity_alarms"]
        totals["errors"] += summary["errors"]
        if summary["errors"] or summary["integrity_alarms"]:
            # Retry the same page next time. Successful rows are idempotent.
            return False
        if not batch.get("has_more"):
            return True
    return False


@contextmanager
def _one_sync_at_a_time():
    """True when this process holds the sync lock; False while another sync (background or Sync now) runs."""
    if connection.vendor != "postgresql":
        yield True
        return
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", [SYNC_LOCK_KEY])
        held = cur.fetchone()[0]
    try:
        yield held
    finally:
        if held:
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", [SYNC_LOCK_KEY])


def _run(user, transport, max_batches: int, *, push: bool, pull: bool) -> dict:
    with _one_sync_at_a_time() as held:
        if not held:
            peer = SyncPeer.objects.filter(pk=1).first()
            return {"status": peer.status if peer else "unpaired", "busy": True,
                    "detail": "A sync is already running. It will finish on its own."}
        return _run_locked(user, transport, max_batches, push=push, pull=pull)


def _run_locked(user, transport, max_batches: int, *, push: bool, pull: bool) -> dict:
    clone.check_copied_database()
    peer = SyncPeer.objects.filter(pk=1).first()
    if peer is None:
        return {"status": "unpaired"}
    if not peer.device_token:
        return {"status": peer.status, "detail": peer.status_detail}  # a copied database: pair it again
    if pause.active():
        return {"status": "paused", "detail": pause.DETAIL}
    pause.end_if_over()
    before = (peer.status, peer.status_detail) if peer.status != SyncPeer.Status.SYNCING else (SyncPeer.Status.IDLE, "")
    transport = transport or HttpTransport()
    supported, stopped = _hello(peer, transport)
    if stopped is not None:
        return stopped
    peer.status, peer.status_detail = SyncPeer.Status.SYNCING, ""
    peer.save(update_fields=["status", "status_detail", "hub_name"])
    owner = _owner(user)
    totals = _new_totals()
    has_more = False
    try:
        if push:
            has_more = not _push(peer, transport, owner, totals, max_batches, supported)
        # A restored server first gets back what it lost: reading its older records now would overwrite them here.
        if pull and not (has_more and peer.rejoin_base is not None):
            has_more = not _pull(peer, transport, owner, totals, max_batches) or has_more
            _ensure_label_block(peer, transport)
    except _Paused:
        _stop(peer, *before)
        return {"status": "paused", "detail": pause.DETAIL, **totals}
    except _UpdateRequired as exc:
        return {**_stop(peer, exc.status, str(exc)), **totals}
    except _Revoked:
        return {**_stop(peer, SyncPeer.Status.REVOKED, REVOKED_DETAIL), **totals}
    except Offline as exc:
        return {**_stop(peer, SyncPeer.Status.OFFLINE, str(exc)), **totals}
    except SyncError as exc:
        return {**_stop(peer, SyncPeer.Status.ERROR, str(exc)), **totals}
    except Exception:  # noqa: BLE001 - a background sync must always leave a readable status
        log.exception("sync failed")
        return {**_stop(peer, SyncPeer.Status.ERROR, "Sync stopped because of an unexpected error. "
                        "The batch it was saving was not applied; try again."), **totals}

    failed = sum(len(totals[key]) for key in ("errors", "push_errors", "integrity_alarms", "push_integrity_alarms"))
    if failed:
        count = "One change" if failed == 1 else f"{failed} changes"
        detail = f"Sync incomplete. {count} could not be applied. Choose Sync now to retry."
        return {**_stop(peer, SyncPeer.Status.ERROR, detail), **totals}

    peer.status, peer.status_detail = SyncPeer.Status.SYNCED, ""
    peer.last_synced_at = timezone.now()
    peer.save(update_fields=["status", "status_detail", "last_synced_at"])
    # Sync's own activity entries from the last round travel every time; they alone are not a change worth an entry.
    records = totals["applied"] + totals["pushed"] - totals["bookkeeping"]
    moved = records > 0 or any(totals[k] for k in ("blobs", "blobs_uploaded", "conflicts", "integrity_alarms",
                                                    "push_integrity_alarms"))
    if moved:  # background sync runs every few minutes: record only the runs that changed something
        audit.record(owner, actions.SYNC_PULL_COMPLETED,
                     target=("sync_peer", peer.pk, peer.hub_name or peer.server_url),
                     detail={"applied": totals["applied"], "blobs": totals["blobs"], "cursor": peer.last_cursor,
                             "alarms": len(totals["integrity_alarms"]), "pushed": totals["pushed"],
                             "blobs_uploaded": totals["blobs_uploaded"], "push_cursor": peer.last_pushed_cursor,
                             "conflicts": len(totals["conflicts"])})
    return {"status": peer.status, "cursor": peer.last_cursor, "push_cursor": peer.last_pushed_cursor,
            "has_more": has_more, **totals}


def rejoin_hub(user, *, transport=None) -> None:
    """Catch up with a server that was restored from an older backup (``restored.rejoin``); the syncs that follow do
    the work. Raises SyncError (plain language) when it cannot start; nothing has changed then."""
    with _one_sync_at_a_time() as held:
        if not held:
            raise SyncError("A sync is running. Try again when it has finished.")
        clone.check_copied_database()
        peer = SyncPeer.objects.filter(pk=1).first()
        if peer is None or not peer.device_token:
            raise SyncError("This computer is not connected to a server.")
        if pause.active():
            raise SyncError(pause.DETAIL)
        body, stopped = _ask_hello(peer, transport or HttpTransport())
        if stopped is not None:
            raise SyncError(stopped["detail"] or "The server cannot sync now. Try again later.")
        with transaction.atomic():
            sent = (_own_record(current_replica(), actions.SYNC_DISCONNECTED) or {}).get("push_cursor")
            if peer.last_pushed_cursor == 0 and type(sent) is int:
                peer.last_pushed_cursor = sent  # paired again since: what was sent before is not sent as new
                peer.save(update_fields=["last_pushed_cursor"])
            restored.rejoin(peer, body)
            audit.record(user, actions.SYNC_REJOINED, target=("sync_peer", 1, peer.hub_name or peer.server_url),
                         detail={"base": peer.rejoin_base, "restore_id": peer.hub_restore_id})


def pull_once(*, user=None, transport=None, max_batches: int = 50) -> dict:
    """Pull everything new from the server, without sending anything (see the module docstring)."""
    return _run(user, transport, max_batches, push=False, pull=True)


def push_once(*, user=None, transport=None, max_batches: int = 50) -> dict:
    """Send this copy's own changes and files to the server, without pulling (see the module docstring)."""
    return _run(user, transport, max_batches, push=True, pull=False)


def sync_once(*, user=None, transport=None, max_batches: int = 50) -> dict:
    """Two-way sync: hello, push this copy's changes, pull the server's, reserve labels. Returns a summary."""
    return _run(user, transport, max_batches, push=True, pull=True)
