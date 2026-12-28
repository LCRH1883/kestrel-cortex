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
    from caseorg_core.platform.rls import rls_context

    if not raw_token or not raw_token.strip():
        raise McpAuthError("Missing MCP token.")
    digest = McpToken.hash_token(raw_token.strip())
    # ai_mcptoken is RLS-protected; actor_id is unknown until the bearer token resolves.
    with rls_context(bypass=True):
        token = (
            McpToken.objects.select_related("proceeding", "created_by")
            .filter(token_sha256=digest)
            .first()
        )
    if token is None or not token.created_by.is_active:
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


def touch_token_last_used(token) -> None:
    """Record token usage with a single atomic UPDATE (safe under concurrent requests)."""
    from django.utils import timezone
    from caseorg_core.ai.models import McpToken

    McpToken.objects.filter(id=token.id).update(last_used_at=timezone.now())


SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"


def handle_jsonrpc_message(
    msg: dict[str, Any],
    *,
    raw_token: str = "",
    default_proceeding: str | None = None,
    authenticated_token=None,
) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 request dict and return a response dict (or None for notifications)."""
    from caseorg_core.platform.rls import rls_context

    has_id = "id" in msg and msg.get("id") is not None
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}

    if not has_id and isinstance(method, str) and method.startswith("notifications/"):
        if authenticated_token is not None:
            with rls_context(
                actor_id=authenticated_token.created_by_id,
                destination=authenticated_token.destination,
            ):
                touch_token_last_used(authenticated_token)
        return None

    if authenticated_token is not None:
        token = authenticated_token
    else:
        try:
            token = authenticate_token(raw_token)
        except McpAuthError as exc:
            return _rpc_error(req_id, -32001, str(exc))

    with rls_context(actor_id=token.created_by_id, destination=token.destination):
        return _dispatch_authenticated_jsonrpc(
            token,
            has_id=has_id,
            req_id=req_id,
            method=method,
            params=params,
            default_proceeding=default_proceeding,
        )


def _dispatch_authenticated_jsonrpc(
    token,
    *,
    has_id: bool,
    req_id: Any,
    method: Any,
    params: Any,
    default_proceeding: str | None,
) -> dict[str, Any] | None:
    touch_token_last_used(token)

    if not has_id:
        return None

    if method == "ping":
        return _rpc_result(req_id, {})

    if method == "initialize":
        requested_version = params.get("protocolVersion") if isinstance(params, dict) else None
        protocol_version = (
            requested_version
            if isinstance(requested_version, str) and requested_version in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        return _rpc_result(
            req_id,
            {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "case-organizer-mcp", "version": "0.1.0"},
            },
        )

    if method == "tools/list":
        from caseorg_core.ai.services.tools import TOOL_DEFINITIONS

        # Add proceeding argument to tool schemas when token is not pinned to a single proceeding
        tools_out = []
        for t in TOOL_DEFINITIONS:
            t_copy = json.loads(json.dumps(t))
            if token.proceeding is None:
                t_copy["inputSchema"]["properties"]["proceeding"] = {
                    "type": "string",
                    "description": "Proceeding code (e.g. C1)",
                }
                if not default_proceeding:
                    req_fields = list(t_copy["inputSchema"].get("required") or [])
                    if "proceeding" not in req_fields:
                        req_fields.append("proceeding")
                    t_copy["inputSchema"]["required"] = req_fields
            tools_out.append(t_copy)
        return _rpc_result(req_id, {"tools": tools_out})

    if method == "tools/call":
        from caseorg_core.ai.models import AgentRun, AiProfile
        from caseorg_core.ai.services.providers import ProviderError, hosted_content
        from caseorg_core.ai.services import left_out, left_out_tools

        tool_name = params.get("name")
        tool_args = dict(params.get("arguments") or {})
        proc_code = tool_args.pop("proceeding", None) or default_proceeding
        try:
            proceeding = _resolve_proceeding(token, proc_code)
        except McpAuthError as exc:
            return _rpc_error(req_id, -32002, str(exc))

        agent_run = AgentRun.objects.filter(mcp_token=token).first()

        # The app's own agents and outside ones alike get no text that gives orders to an AI, only a note in its place.
        with left_out.collecting() as unread:
            result = left_out_tools.call(
                str(tool_name or ""),
                tool_args,
                user=token.created_by,
                proceeding=proceeding,
                destination=token.destination,
                run_id=agent_run.run_id if agent_run is not None else f"mcp:{token.id}",
                provider_name=agent_run.agent_id if agent_run is not None else f"mcp:{token.name}",
                model_id=(agent_run.model_id if agent_run is not None and agent_run.model_id else token.destination),
                agent_run=agent_run,
            )
        if agent_run is not None:
            # Before the answer leaves: a run may only be continued while everything it read is still allowed.
            from caseorg_core.ai.services import agent_reads

            agent_reads.record(agent_run, str(tool_name or ""), result, user=token.created_by,
                               destination=token.destination)
            left_out_tools.record(agent_run, unread)
        if token.destination == AiProfile.Destination.HOSTED_AI:
            try:
                result = hosted_content(proceeding, result)
            except ProviderError as exc:
                return _rpc_error(req_id, -32603, str(exc))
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
