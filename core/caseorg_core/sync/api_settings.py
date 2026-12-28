"""Settings → Sync (/api/settings/sync/…).

On the hub: paired desktops, pairing codes, per-case policy and (S4) sync conflicts to resolve. On a
desktop (S3/S4): its connection to a server — status, pair, choices, sync now (send, then receive),
disconnect.

Signed-in staff only (the owner account is staff), except ``status``, which any signed-in user may read
(it feeds the small sync indicator in the top bar). Token hashes and the desktop's device token are never
returned; a pairing code is shown once, when it is created.
"""

from __future__ import annotations

import logging
import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django_q.tasks import async_task
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.platform import version

from . import client, conflicts as conflict_service, pause
from .identity import current_replica, object_for, uuids_for
from .models import SyncCasePolicy, SyncConflict, SyncDevice, SyncPairingCode, SyncPeer
from .transport import SyncError

log = logging.getLogger(__name__)
MAX_TTL_MINUTES = 60
POLICY_FIELDS = ("keep_local_only", "allow_privileged_sync")


def _device(d: SyncDevice) -> dict:
    return {
        "id": d.pk,
        "name": d.name,
        "replica_uuid": str(d.replica_uuid),
        "user": d.user.get_username(),
        "token_prefix": d.token_prefix,
        "last_cursor": d.last_cursor,
        "last_seen_at": d.last_seen_at,
        "created_at": d.created_at,
        "revoked_at": d.revoked_at,
        "active": d.is_active,
    }


def _policy(p: SyncCasePolicy) -> dict:
    return {
        "proceeding_uuid": str(p.proceeding_uuid),
        "keep_local_only": p.keep_local_only,
        "allow_privileged_sync": p.allow_privileged_sync,
        "updated_at": p.updated_at,
        "updated_by": p.updated_by.get_username() if p.updated_by else None,
    }


def _shared_site(user) -> bool:
    return get_user_model().objects.filter(is_active=True).exclude(pk=user.pk).exists()


@api_view(["GET"])
@permission_classes([IsAdminUser])
def devices(request: Request) -> Response:
    codes = SyncPairingCode.objects.filter(used_at__isnull=True, expires_at__gt=timezone.now())
    return Response({
        "shared_site": _shared_site(request.user),
        "devices": [_device(d) for d in SyncDevice.objects.select_related("user")],
        "pairing_codes": [
            {"id": c.pk, "code_prefix": c.code_prefix, "device_name": c.device_name, "expires_at": c.expires_at}
            for c in codes
        ],
    })


@api_view(["POST"])
@permission_classes([IsAdminUser])
def create_pairing_code(request: Request) -> Response:
    name = request.data.get("device_name") or ""
    ttl = request.data.get("ttl_minutes", 15)
    if not isinstance(name, str):
        return Response({"detail": "device_name must be text."}, status=400)
    if isinstance(ttl, bool) or not isinstance(ttl, int) or not 1 <= ttl <= MAX_TTL_MINUTES:
        return Response({"detail": f"ttl_minutes must be a whole number from 1 to {MAX_TTL_MINUTES}."}, status=400)
    if _shared_site(request.user) and request.data.get("trust_site") is not True:
        return Response({"detail": "Confirm that everyone using this desktop may access this site's cases."},
                        status=400)
    code, raw = SyncPairingCode.issue(request.user, device_name=name.strip(), ttl_minutes=ttl)
    return Response({"id": code.pk, "code": raw, "code_prefix": code.code_prefix, "expires_at": code.expires_at},
                    status=201)


@api_view(["POST"])
@permission_classes([IsAdminUser])
def revoke_device(request: Request, device_id: int) -> Response:
    with transaction.atomic():
        device = get_object_or_404(SyncDevice.objects.select_for_update(), pk=device_id)
        if device.revoked_at is None:
            device.revoked_at = timezone.now()
            device.save(update_fields=["revoked_at"])
            audit.record(request.user, actions.SYNC_DEVICE_REVOKED, request=request,
                         target=("sync_device", device.pk, device.name),
                         detail={"replica_uuid": str(device.replica_uuid), "token_prefix": device.token_prefix})
    return Response(_device(device))


@api_view(["GET"])
@permission_classes([IsAdminUser])
def policies(request: Request) -> Response:
    return Response({"policies": [_policy(p) for p in SyncCasePolicy.objects.select_related("updated_by")]})


@api_view(["GET"])
@permission_classes([IsAdminUser])
def cases(request: Request) -> Response:
    """Every case on this copy with its sync uuid and policy (defaults when none is stored)."""
    proceedings = list(Proceeding.objects.order_by("code"))
    uuids = uuids_for(Proceeding.objects.filter(pk__in=[p.pk for p in proceedings]))
    stored = {p.proceeding_uuid: p for p in SyncCasePolicy.objects.filter(proceeding_uuid__in=uuids.values())}
    out = []
    for p in proceedings:
        if p.pk not in uuids:
            continue
        policy = stored.get(uuids[p.pk]) or SyncCasePolicy()
        out.append({"uuid": str(uuids[p.pk]), "code": p.code, "name": p.label or p.title or p.code,
                    **{k: getattr(policy, k) for k in POLICY_FIELDS}})
    return Response({"cases": out})


@api_view(["PUT"])
@permission_classes([IsAdminUser])
def policy_detail(request: Request, proceeding_uuid) -> Response:
    try:
        proceeding = object_for(Proceeding, proceeding_uuid)
    except Proceeding.DoesNotExist:
        return Response({"detail": "No such case."}, status=404)
    changes = {k: request.data[k] for k in POLICY_FIELDS if k in request.data}
    if not all(isinstance(v, bool) for v in changes.values()):
        return Response({"detail": f"{' and '.join(POLICY_FIELDS)} must be true or false."}, status=400)
    with transaction.atomic():
        policy, _ = SyncCasePolicy.objects.select_for_update().get_or_create(proceeding_uuid=proceeding_uuid)
        before = {k: getattr(policy, k) for k in POLICY_FIELDS}
        for key, value in changes.items():
            setattr(policy, key, value)
        policy.updated_by = request.user
        policy.save()
        after = {k: getattr(policy, k) for k in POLICY_FIELDS}
        if after != before:
            audit.record(request.user, actions.SYNC_POLICY_CHANGED, request=request, proceeding=proceeding,
                         target=proceeding, detail={"before": before, "after": after})
    return Response(_policy(policy))


# --------------------------------------------------------------------------- conflicts (S4, hub)

RECENT_RESOLVED = 20


@api_view(["GET"])
@permission_classes([IsAdminUser])
def conflicts(request: Request) -> Response:
    """Pending conflicts, and the most recently resolved ones with ``?resolved=1``.

    Products first record (or close) their own local conflicts, such as two separately created links to one
    passage that a person must compare. A failure there never hides the conflicts already recorded.
    """
    try:
        conflict_service.refresh()
    except Exception:  # noqa: BLE001
        log.exception("could not refresh product sync conflicts")
    qs = SyncConflict.objects.select_related("device", "resolved_by")
    out = {"conflicts": [conflict_service.describe(c, request.user) for c in qs.filter(status=SyncConflict.Status.PENDING)]}
    if request.query_params.get("resolved") in ("1", "true"):
        done = qs.exclude(status=SyncConflict.Status.PENDING).order_by("-resolved_at", "-id")[:RECENT_RESOLVED]
        out["resolved"] = [conflict_service.describe(c, request.user) for c in done]
    return Response(out)


@api_view(["POST"])
@permission_classes([IsAdminUser])
@transaction.atomic
def resolve_conflict(request: Request, conflict_id: int) -> Response:
    choice = request.data.get("choice")
    try:
        c = conflict_service.resolve(conflict_id, choice, request.user, review_token=request.data.get("review_token"),
                                     shown_token=request.data.get("shown_token"), picks=request.data.get("picks"))
    except SyncConflict.DoesNotExist:
        return Response({"detail": "No such conflict."}, status=404)
    except conflict_service.Changed as exc:
        return Response({"detail": str(exc)}, status=409)
    except conflict_service.CannotResolve as exc:
        return Response({"detail": str(exc)}, status=400)
    described = conflict_service.describe(c, request.user)
    audit.record(request.user, actions.SYNC_CONFLICT_RESOLVED, request=request,
                 target=("sync_conflict", c.pk, c.model_label),
                 detail={"choice": c.status, "kind": described["kind"],
                         "linked_ids": getattr(c, "resolved_conflict_ids", []),
                         "model": c.model_label, "row_uuid": str(c.row_uuid), "op": c.op,
                         "device": c.device.name if c.device else None, "fields": c.changed_fields})
    return Response(described)


# --------------------------------------------------------------------------- this desktop's server (S3)

PEER_FIELDS = ("file_mode", "sync_all_cases", "selected_proceeding_uuids")


def _peer(p: SyncPeer | None, user=None) -> dict | None:
    if p is None:
        return None
    return {
        "server_url": p.server_url,
        "hub_name": p.hub_name,
        "hub_replica_uuid": str(p.hub_replica_uuid),
        "token_prefix": p.token_prefix,
        "status": p.status,
        "status_label": p.get_status_display(),
        "status_detail": p.status_detail,
        "last_cursor": p.last_cursor,
        "last_pushed_cursor": p.last_pushed_cursor,
        "last_synced_at": p.last_synced_at,
        "paired_at": p.paired_at,
        "pause": pause.state(p, user),
        "file_mode": p.file_mode,
        "sync_all_cases": p.sync_all_cases,
        "selected_proceeding_uuids": [str(u) for u in p.selected_proceeding_uuids or []],
    }


def _replica() -> dict:
    r = current_replica()
    return {"uuid": str(r.uuid), "name": r.name, "role": r.role}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def status(request: Request) -> Response:
    p = SyncPeer.objects.select_related("paused_by").filter(pk=1).first()
    paused = p is not None and pause.state(p) is not None
    return Response({
        "edition": getattr(settings, "CASEORG_MODE", version.EDITION),
        "replica": _replica(),
        "peer": _peer(p, request.user),
        # Counted only while paused: otherwise the next run, two minutes away at most, sends them.
        "waiting": pause.waiting(p, request.user) if paused and request.user.is_staff else None,
    })


@api_view(["POST"])
@permission_classes([IsAdminUser])
def pair(request: Request) -> Response:
    server_url, code = request.data.get("server_url"), request.data.get("pairing_code")
    name = request.data.get("device_name") or ""
    if not all(isinstance(v, str) for v in (server_url, code, name)) or not server_url.strip() or not code.strip():
        return Response({"detail": "Enter the server address and the pairing code."}, status=400)
    try:
        peer = client.pair_with_hub(server_url, code, name, request.user)
    except SyncError as exc:
        return Response({"detail": str(exc)}, status=400)
    # Sync straight away in the background: this copy's cases go up first, then the server hands out
    # numbers that continue after them (reserving before the first push would restart numbering at 0001).
    transaction.on_commit(lambda: async_task("caseorg_core.sync.tasks.run_background_sync"))
    return Response(_peer(peer), status=201)


def _valid_peer_changes(data) -> dict | str:
    changes = {k: data[k] for k in PEER_FIELDS if k in data}
    if "file_mode" in changes and changes["file_mode"] not in SyncPeer.FileMode.values:
        return "file_mode must be all or on_demand."
    if "sync_all_cases" in changes and not isinstance(changes["sync_all_cases"], bool):
        return "sync_all_cases must be true or false."
    if "selected_proceeding_uuids" in changes:
        chosen = changes["selected_proceeding_uuids"]
        try:
            changes["selected_proceeding_uuids"] = sorted({str(uuid.UUID(str(u))) for u in chosen})
        except (TypeError, ValueError):
            return "selected_proceeding_uuids must be a list of case ids."
    return changes


@api_view(["PUT"])
@permission_classes([IsAdminUser])
def peer(request: Request) -> Response:
    changes = _valid_peer_changes(request.data)
    if isinstance(changes, str):
        return Response({"detail": changes}, status=400)
    with transaction.atomic():
        p = SyncPeer.objects.select_for_update().filter(pk=1).first()
        if p is None:
            return Response({"detail": "This computer is not paired with a server."}, status=404)
        widened = (changes.get("sync_all_cases") is True and not p.sync_all_cases) or bool(
            set(changes.get("selected_proceeding_uuids", [])) - {str(u) for u in p.selected_proceeding_uuids or []})
        for key, value in changes.items():
            setattr(p, key, value)
        if widened:
            p.hub_position = max(p.hub_position, p.last_cursor)
            p.last_cursor = 0  # pull again from the start so newly chosen cases arrive (applying is idempotent)
            p.last_pushed_cursor = 0  # and resend earlier local rows for newly chosen cases
        p.save()
    return Response(_peer(p, request.user))


@api_view(["POST"])
@permission_classes([IsAdminUser])
def pull(request: Request) -> Response:
    if not SyncPeer.objects.filter(pk=1).exists():
        return Response({"detail": "This computer is not paired with a server."}, status=404)
    result = client.sync_once(user=request.user)
    return Response({"peer": _peer(SyncPeer.objects.filter(pk=1).first(), request.user), "result": result})


@api_view(["POST"])
@permission_classes([IsAdminUser])
def rejoin(request: Request) -> Response:
    """"Compare and continue" after the server was restored from an older backup (restored.py)."""
    if not SyncPeer.objects.filter(pk=1).exists():
        return Response({"detail": "This computer is not paired with a server."}, status=404)
    try:
        client.rejoin_hub(request.user)
    except SyncError as exc:
        return Response({"detail": str(exc)}, status=400)
    transaction.on_commit(lambda: async_task("caseorg_core.sync.tasks.run_background_sync"))
    return Response(_peer(SyncPeer.objects.get(pk=1)))


@api_view(["POST"])
@permission_classes([IsAdminUser])
def pause_sync(request: Request) -> Response:
    """``{"until": "<date and time with its time zone>"}``, or null to pause until someone resumes."""
    raw = request.data.get("until", "")
    until = None
    if raw is not None:
        try:
            until = parse_datetime(raw) if isinstance(raw, str) else None
        except ValueError:
            until = None
        if until is None or timezone.is_naive(until):
            return Response({"detail": "until must be a date and time with its time zone, or null."}, status=400)
        if until <= timezone.now():
            return Response({"detail": "Choose a time that has not passed."}, status=400)
    if not pause.start(request.user, until):
        return Response({"detail": "This computer is not paired with a server."}, status=404)
    return Response(_peer(SyncPeer.objects.get(pk=1), request.user))


@api_view(["POST"])
@permission_classes([IsAdminUser])
def resume_sync(request: Request) -> Response:
    if not SyncPeer.objects.filter(pk=1).exists():
        return Response({"detail": "This computer is not paired with a server."}, status=404)
    if pause.resume(request.user):
        transaction.on_commit(lambda: async_task("caseorg_core.sync.tasks.run_background_sync"))
    return Response(_peer(SyncPeer.objects.get(pk=1), request.user))


@api_view(["POST"])
@permission_classes([IsAdminUser])
def disconnect(request: Request) -> Response:
    client.disconnect_from_hub(request.user)
    return Response({"replica": _replica(), "peer": None})
