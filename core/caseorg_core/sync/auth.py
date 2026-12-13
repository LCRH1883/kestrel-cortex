"""Device-token authentication for the sync protocol (/api/sync/v1/).

A paired desktop authenticates with ``Authorization: Bearer cxs_…`` only. Session cookies are never
accepted on these endpoints, which is the only reason they are CSRF-exempt (as with ``ai/mcp_http.py``).
Tokens are never logged. Missing, unknown or revoked tokens get 401 with ``WWW-Authenticate: Bearer``.
"""

from __future__ import annotations

import json
from functools import wraps

from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from caseorg_core.platform.rls import rls_context

from .models import SyncDevice

MAX_JSON_BYTES = 1024 * 1024


class BadRequest(Exception):
    """A malformed request; the message is shown to the client."""


def error(message: str, status: int, **extra) -> JsonResponse:
    return JsonResponse({"detail": message, **extra}, status=status)


def bearer_token(request: HttpRequest) -> str | None:
    parts = (request.META.get("HTTP_AUTHORIZATION") or "").strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def authenticate(request: HttpRequest) -> SyncDevice | None:
    """The active device for this request's bearer token, with ``last_seen_at`` updated."""
    device = SyncDevice.authenticate(bearer_token(request) or "")
    if device is not None:
        device.last_seen_at = timezone.now()
        SyncDevice.objects.filter(pk=device.pk).update(last_seen_at=device.last_seen_at)
    return device


def json_body(request: HttpRequest, max_bytes: int = MAX_JSON_BYTES) -> dict:
    """The request's JSON object body. Raises BadRequest."""
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        raise BadRequest("Invalid Content-Length") from None
    if length > max_bytes:
        raise BadRequest("Request body is too large")
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BadRequest("Request body must be JSON") from None
    if not isinstance(data, dict):
        raise BadRequest("Request body must be a JSON object")
    return data


def _method_not_allowed(methods) -> JsonResponse:
    resp = error("Method not allowed", 405)
    resp["Allow"] = ", ".join(methods)
    return resp


def sync_endpoint(*methods: str, device: bool = True):
    """Decorate a sync view: CSRF-exempt, allowed methods, bearer device auth (sets ``request.sync_device``).

    ``device=False`` is for pairing, which authenticates with a one-time code instead.
    A ``BadRequest`` raised by the view becomes a 400.
    """

    def decorate(view):
        @csrf_exempt
        @wraps(view)
        def wrapped(request: HttpRequest, *args, **kwargs):
            if request.method not in methods:
                return _method_not_allowed(methods)
            if device:
                request.sync_device = authenticate(request)
                if request.sync_device is None:
                    resp = error("Missing, unknown or revoked device token.", 401)
                    resp["WWW-Authenticate"] = 'Bearer realm="sync"'
                    return resp
            try:
                if device:
                    # Act as the paired user, as a signed-in request would (RlsContextMiddleware): without it the
                    # row-level security on sensitive tables hides use grants from pulls and refuses them in pushes.
                    with rls_context(actor_id=request.sync_device.user_id):
                        return view(request, *args, **kwargs)
                return view(request, *args, **kwargs)
            except BadRequest as exc:
                return error(str(exc), 400)

        return wrapped

    return decorate
