"""Sync protocol on the hub: pairing, the version handshake, label blocks (S1), changes (S3) and push (S4).

All under /api/sync/v1/.

Every endpoint except ``pair`` needs a device bearer token (``auth.sync_endpoint``). ``pair`` is
authenticated by a one-time pairing code that a staff user created in Settings → Sync.
Blob transfer (S2) lives in ``api_blobs.py``; staff management in ``api_settings.py``.
"""

from __future__ import annotations

import hashlib
import uuid

from django.db import transaction
from django.http import JsonResponse

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.platform import sign_in_wait, version

from . import compat, hooks, labels, push, registry, restored, serializer
from .auth import BadRequest, error, json_body, sync_endpoint
from .identity import current_replica
from .models import Replica, SyncDevice, SyncPairingCode

DEFAULT_BLOCK = 50
MAX_BLOCK = 500
MAX_PUSH_BYTES = 32 * 1024 * 1024


def _uuid(value, name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        raise BadRequest(f"{name} must be a UUID") from None


latest_cursor = serializer.latest_cursor


def _server_facts() -> dict:
    return {
        "server_version": version.APP_VERSION,
        "sync_protocol": version.SYNC_PROTOCOL,
        "sync_capabilities": hooks.capabilities(),
        "schema_fingerprint": version.schema_state()["fingerprint"],
    }


@sync_endpoint("POST")
def hello(request):
    """Version and schema handshake. The desktop syncs only when ``ok`` is true."""
    device: SyncDevice = request.sync_device
    data = json_body(request)
    if "replica_uuid" in data and _uuid(data["replica_uuid"], "replica_uuid") != device.replica_uuid:
        return error("This token belongs to another desktop.", 403)
    app_version = compat.plain_version(str(data.get("app_version") or ""))
    if app_version != device.app_version:
        device.app_version = app_version
        SyncDevice.objects.filter(pk=device.pk).update(app_version=app_version)
    facts = _server_facts()
    status = compat.compare(
        client_protocol=data.get("sync_protocol"),
        client_fingerprint=str(data.get("schema_fingerprint") or ""),
        client_version=str(data.get("app_version") or ""),
        server_protocol=facts["sync_protocol"],
        server_fingerprint=facts["schema_fingerprint"],
        server_version=facts["server_version"],
    )
    replica = current_replica()
    return JsonResponse({
        "ok": status != compat.PROTOCOL_MISMATCH,
        "status": status,
        "detail": compat.DETAILS[status],
        **facts,
        "replica_uuid": str(replica.uuid),
        "replica_name": replica.name,
        "latest_cursor": latest_cursor(),
        "restores": restored.restores(),  # restored.py; older desktops ignore it
    })


@sync_endpoint("POST", device=False)
def pair(request):
    """Exchange a one-time pairing code for a device token (returned once, never stored)."""
    data = json_body(request)
    replica_uuid = _uuid(data.get("replica_uuid"), "replica_uuid")
    name = str(data.get("device_name") or "").strip()
    expected = _uuid(data["expected_hub_uuid"], "expected_hub_uuid") if "expected_hub_uuid" in data else None
    attempt = sign_in_wait.begin_pairing(request)
    if attempt.wait_s:
        refused = sign_in_wait.refusal(attempt)
        response = error(refused.pop("detail"), 429, **refused)
        response["Retry-After"] = str(attempt.wait_s)
        return response
    response = _pair(request, data, replica_uuid, name, expected)
    if response.status_code != 403:  # 403: the code was wrong; any other refusal is not a guess
        attempt.succeeded()
    return response


def _pair(request, data: dict, replica_uuid, name: str, expected) -> JsonResponse:
    with transaction.atomic():
        code = SyncPairingCode.consume(str(data.get("pairing_code") or ""))
        if code is None:
            return error("This pairing code is not valid, has expired or was already used.", 403)
        replica = current_replica()
        if replica_uuid == replica.uuid:
            transaction.set_rollback(True)
            return error("A copy cannot pair with itself.", 400)
        if expected is not None and replica.uuid != expected:
            transaction.set_rollback(True)
            return error("This desktop is bound to another site. Use a fresh installation.", 409)
        try:
            device, raw = SyncDevice.mint(name or code.device_name or "Desktop", replica_uuid, code.created_by)
        except PermissionError as exc:
            transaction.set_rollback(True)
            return error(str(exc), 409)
        audit.record(
            code.created_by, actions.SYNC_DEVICE_PAIRED, request=request,
            target=("sync_device", device.pk, device.name),
            detail={"replica_uuid": str(replica_uuid), "token_prefix": device.token_prefix},
        )
    return JsonResponse({
        "device_id": device.pk,
        "device_token": raw,
        "token_prefix": device.token_prefix,
        "hub_replica_uuid": str(replica.uuid),
        "hub_name": replica.name,
        **_server_facts(),
    }, status=201)


@sync_endpoint("POST")
def reserve_labels(request):
    """Reserve a block of a label series for the calling desktop (hub only)."""
    data = json_body(request)
    series = data.get("series")
    if not isinstance(series, str) or not series.strip() or len(series) > 120:
        raise BadRequest("series must be a non-empty string of at most 120 characters")
    size = data.get("size", DEFAULT_BLOCK)
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= MAX_BLOCK:
        raise BadRequest(f"size must be a whole number from 1 to {MAX_BLOCK}")
    if current_replica().role != Replica.Role.HUB:
        raise BadRequest("Only the server hands out label blocks.")
    try:
        block = labels.reserve_block(series, size, request.sync_device.replica_uuid)
    except (PermissionError, ValueError) as exc:
        raise BadRequest(str(exc)) from None
    return JsonResponse({
        "series": block.series,
        "start": block.start,
        "end": block.end,
        "next_value": block.next_value,
        "replica": str(block.replica),
    })


def _int_param(request, name: str, default: int, low: int, high: int) -> int:
    raw = request.GET.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except ValueError:
        raise BadRequest(f"{name} must be a whole number") from None
    if not low <= value <= high:
        raise BadRequest(f"{name} must be from {low} to {high}")
    return value


@sync_endpoint("GET")
def changes(request):
    """One batch of changes after ``since`` that this desktop may receive (see serializer.py)."""
    device: SyncDevice = request.sync_device
    since = _int_param(request, "since", 0, 0, 2**63 - 1)
    limit = _int_param(request, "limit", serializer.DEFAULT_LIMIT, 1, serializer.MAX_LIMIT)
    raw = (request.GET.get("proceedings") or "").strip()
    subset = {_uuid(part.strip(), "proceedings") for part in raw.split(",") if part.strip()} or None
    batch = serializer.export_changes(device, since=since, limit=limit, proceeding_uuids=subset,
                                      include_own=request.GET.get("own") == "1")
    supported = set(request.GET.get("capabilities", "").split(","))
    if not hooks.supports_batch(batch["changes"], supported):
        return error("Update the desktop app to receive the next group of records, then sync again.",
                     409, code=compat.UPDATE_DESKTOP)
    if since > device.last_cursor:
        device.last_cursor = since
        SyncDevice.objects.filter(pk=device.pk).update(last_cursor=since)
    return JsonResponse(batch)


def _refused_digest(errors: list[dict]) -> str:
    """A short digest of the refused row identities. The desktop retries them every round."""
    rows = sorted({f"{e.get('table')}:{e.get('uuid')}" for e in errors})
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()[:16] if rows else ""


def _last_refused(device: SyncDevice) -> str:
    detail = AuditEvent.objects.filter(
        action=actions.SYNC_PUSH_RECEIVED, target_type="sync_device", target_id=str(device.pk),
    ).order_by("-pk").values_list("detail", flat=True).first()
    return (detail or {}).get("refused") or ""


@sync_endpoint("POST")
def push_changes(request):
    """Apply a desktop's own changes (S4, see push.py). Only the server (hub) accepts pushes."""
    device: SyncDevice = request.sync_device
    if current_replica().role != Replica.Role.HUB:
        raise BadRequest("Only the server accepts changes from desktops.")
    data = json_body(request, MAX_PUSH_BYTES)
    cursor, changes = data.get("last_pulled_cursor", 0), data.get("changes")
    if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
        raise BadRequest("last_pulled_cursor must be a whole number")
    if not isinstance(changes, list) or len(changes) > push.MAX_CHANGES:
        raise BadRequest(f"changes must be a list of at most {push.MAX_CHANGES} changes")
    if not all(isinstance(c, dict) for c in changes):
        raise BadRequest("Every change must be a JSON object")
    if any(not isinstance(c.get("table"), str) or not c["table"].strip() for c in changes):
        raise BadRequest("Every change must identify its table.")
    tables = {model._meta.db_table for model in registry.all_models()}
    if any(c["table"] not in tables for c in changes):
        return error(compat.UPDATE_SERVER_FOR_RECORDS, 409, code=compat.UPDATE_SERVER)
    try:
        result = push.receive(device, changes, cursor)
    except push.Refused as exc:
        raise BadRequest(str(exc)) from None
    # The desktop's own sync entries arrive every round; they alone are not worth a new entry (no ping-pong).
    refused = _refused_digest(result["errors"])
    if (result["applied"] - result.get("bookkeeping", 0) or result["conflicts"] or result["integrity_alarms"]
            or (refused and refused != _last_refused(device))):
        audit.record(device.user, actions.SYNC_PUSH_RECEIVED, request=request,
                     target=("sync_device", device.pk, device.name),
                     detail={"replica_uuid": str(device.replica_uuid), "applied": result["applied"],
                             "skipped": result["skipped"], "conflicts": len(result["conflicts"]),
                             "alarms": len(result["integrity_alarms"]), "errors": len(result["errors"]),
                             "refused": refused})
    return JsonResponse(result)
