"""Local stdio MCP server (JSON-RPC 2.0) for Codex, Claude Code, and Hermes Agent.

Usage:
    python -m ai.mcp_server --token <token> [--proceeding <CODE>]
    CASEORG_MCP_TOKEN=<token> python -m ai.mcp_server

Every tool call authenticates against ``McpToken`` (checking expiry & revocation)
and enforces ``token.destination`` (``local_ai`` vs ``hosted_ai``) and optional
``token.proceeding`` pinning.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any


def _ensure_django() -> None:
    import django
    from django.conf import settings

    if not settings.configured:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        django.setup()


class McpAuthError(Exception):
    pass


def authenticate_token(raw_token: str):
    """Validate an MCP bearer token against McpToken (revocation & expiry checked live)."""
    from django.utils import timezone
    from caseorg_core.ai.models import McpToken

    if not raw_token or not raw_token.strip():
        raise McpAuthError("Missing MCP token.")
    digest = McpToken.hash_token(raw_token.strip())
    token = (
        McpToken.objects.select_related("proceeding", "created_by")
        .filter(token_sha256=digest)
        .first()
    )
    if token is None:
        raise McpAuthError("Invalid MCP token.")
    if token.revoked_at is not None:
        raise McpAuthError("MCP token has been revoked.")
    if token.expires_at is not None and token.expires_at <= timezone.now():
        raise McpAuthError("MCP token has expired.")
    return token


def _resolve_proceeding(token, proceeding_code: str | None):
    from caseorg_core.cases.models import Proceeding

    if token.proceeding is not None:
        if proceeding_code and proceeding_code != token.proceeding.code:
            raise McpAuthError(f"Token is pinned to proceeding {token.proceeding.code}; access to {proceeding_code} denied.")
        return token.proceeding
    if not proceeding_code:
        raise McpAuthError("proceeding code is required for a multi-proceeding MCP token.")
    proc = Proceeding.objects.filter(code=proceeding_code).first()
    if proc is None:
        raise McpAuthError(f"Proceeding {proceeding_code!r} not found.")
    return proc


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _rpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def handle_jsonrpc_message(
    msg: dict[str, Any],
    *,
    raw_token: str,
    default_proceeding: str | None = None,
) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 request dict and return a response dict (or None for notifications)."""
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None

    try:
        token = authenticate_token(raw_token)
    except McpAuthError as exc:
        return _rpc_error(req_id, -32001, str(exc))

    if method == "initialize":
        return _rpc_result(
            req_id,
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "case-organizer-mcp", "version": "0.1.0"},
            },
        )

    if method == "tools/list":
        from caseorg_core.ai.services.tools import TOOL_DEFINITIONS

        # Add optional proceeding argument to tool schemas when token is not pinned to a single proceeding
        tools_out = []
        for t in TOOL_DEFINITIONS:
            t_copy = json.loads(json.dumps(t))
            if token.proceeding is None:
                t_copy["inputSchema"]["properties"]["proceeding"] = {
                    "type": "string",
                    "description": "Proceeding code (e.g. C1)",
                }
            tools_out.append(t_copy)
        return _rpc_result(req_id, {"tools": tools_out})

    if method == "tools/call":
        from caseorg_core.ai.services.tools import dispatch_tool

        tool_name = params.get("name")
        tool_args = dict(params.get("arguments") or {})
        proc_code = tool_args.pop("proceeding", None) or default_proceeding
        try:
            proceeding = _resolve_proceeding(token, proc_code)
        except McpAuthError as exc:
            return _rpc_error(req_id, -32002, str(exc))

        result = dispatch_tool(
            str(tool_name or ""),
            tool_args,
            user=token.created_by,
            proceeding=proceeding,
            destination=token.destination,
            run_id=f"mcp:{token.id}",
            provider_name=f"mcp:{token.name}",
            model_id=token.destination,
        )
        return _rpc_result(
            req_id,
            {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": "error" in result,
            },
        )

    return _rpc_error(req_id, -32601, f"Method not found: {method!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Case Organizer local stdio MCP server")
    parser.add_argument("--token", default=os.environ.get("CASEORG_MCP_TOKEN", ""), help="Scoped MCP token")
    parser.add_argument("--proceeding", default=os.environ.get("CASEORG_PROCEEDING", ""), help="Default proceeding code")
    args = parser.parse_args(argv)

    _ensure_django()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = _rpc_error(None, -32700, f"Parse error: {exc}")
        else:
            resp = handle_jsonrpc_message(
                msg,
                raw_token=args.token,
                default_proceeding=args.proceeding or None,
            )
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
