"""Streamable HTTP MCP endpoint (/mcp) using JSON-RPC 2.0 and Bearer McpToken auth.

Security properties:
- Authenticates strictly via ``Authorization: Bearer <token>`` against ``McpToken``.
  Session cookies are never accepted here; this view is CSRF-exempt for that reason only.
- Tokens are never logged. Missing, invalid, revoked, or expired tokens return HTTP 401
  with ``WWW-Authenticate: Bearer``.
- In desktop/local mode (``CASEORG_EDITION=desktop`` or ``CASEORG_TARGET=desktop``/``local``),
  non-loopback requests are rejected with HTTP 403 unless ``settings.MCP_HTTP_ALLOW_REMOTE``
  is explicitly set to ``True``. In server mode, remote requests behind a reverse proxy are
  permitted.
- Every tool call dispatches through ``mcp_server.handle_jsonrpc_message`` ->
  ``tools.dispatch_tool`` so ``documents/scope.py`` and ``review/policy.py`` apply identically
  to stdio MCP.
"""

from __future__ import annotations

import json
import os

from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from caseorg_core.ai.mcp_server import McpAuthError, _rpc_error, authenticate_token, handle_jsonrpc_message
from caseorg_core.platform.loopback import is_loopback_request
from caseorg_core.platform.network_share import is_shared


def is_remote_allowed() -> bool:
    """Return True when non-loopback clients may connect to /mcp."""
    if is_shared():
        return False
    override = getattr(settings, "MCP_HTTP_ALLOW_REMOTE", None)
    if override is not None:
        return bool(override)
    target = (os.environ.get("CASEORG_TARGET") or "").strip().lower()
    if target in ("desktop", "local"):
        return False
    edition = (os.environ.get("CASEORG_EDITION") or "server").strip().lower()
    if edition in ("desktop", "local"):
        return False
    return True


def _extract_bearer_token(request: HttpRequest) -> str | None:
    auth = (request.META.get("HTTP_AUTHORIZATION") or "").strip()
    if not auth:
        return None
    parts = auth.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def _unauthorized(message: str) -> JsonResponse:
    resp = JsonResponse({"error": message}, status=401)
    resp["WWW-Authenticate"] = 'Bearer realm="mcp"'
    return resp


@csrf_exempt
def mcp_endpoint(request: HttpRequest) -> HttpResponse:
    """Streamable HTTP MCP JSON-RPC 2.0 endpoint (POST /mcp)."""
    if request.method != "POST":
        resp = JsonResponse({"error": "Method not allowed. Use POST with JSON-RPC 2.0."}, status=405)
        resp["Allow"] = "POST"
        return resp

    if not is_remote_allowed() and not is_loopback_request(request):
        return JsonResponse(
            {"error": "MCP HTTP endpoint is restricted to loopback addresses in desktop/local mode."},
            status=403,
        )

    raw_token = _extract_bearer_token(request)
    if not raw_token:
        return _unauthorized("Missing or invalid Authorization: Bearer token.")

    try:
        token = authenticate_token(raw_token)
    except McpAuthError as exc:
        return _unauthorized(str(exc))

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return JsonResponse(_rpc_error(None, -32700, f"Parse error: {exc}"), status=400)

    if not isinstance(body, dict):
        return JsonResponse(_rpc_error(None, -32600, "Invalid Request: expected a JSON-RPC 2.0 object."), status=400)

    default_proceeding = (
        request.GET.get("proceeding")
        or request.META.get("HTTP_X_CASEORG_PROCEEDING")
        or None
    )
    if default_proceeding:
        default_proceeding = default_proceeding.strip() or None

    rpc_response = handle_jsonrpc_message(
        body,
        raw_token=raw_token,
        default_proceeding=default_proceeding,
        authenticated_token=token,
    )
    if rpc_response is None:
        return HttpResponse(status=202)
    return JsonResponse(rpc_response, status=200)
