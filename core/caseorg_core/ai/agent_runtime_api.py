"""Settings API for AI agent runtime permissions, storage inspection, and cleanup."""

from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.ai.api import can_manage_ai_settings
from caseorg_core.ai.models import AgentRuntimeConfig
from caseorg_core.audit import actions
from caseorg_core.ai.services import agent_runtime


def _serialize_config(cfg: AgentRuntimeConfig) -> dict:
    return {
        "allow_scratch_file_tools": cfg.allow_scratch_file_tools,
        "allow_web_search": cfg.allow_web_search,
        "persist_cli_sessions": cfg.persist_cli_sessions,
        "auto_cleanup_enabled": cfg.auto_cleanup_enabled,
        "retention_days": cfg.retention_days,
        "max_storage_mb": cfg.max_storage_mb,
        "keep_previous_versions": cfg.keep_previous_versions,
        "last_cleanup_at": cfg.last_cleanup_at.isoformat() if cfg.last_cleanup_at else None,
        "last_cleanup_freed_bytes": cfg.last_cleanup_freed_bytes,
        "last_cleanup_summary": cfg.last_cleanup_summary,
        "next_run": agent_runtime.next_cleanup_run(),
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def agent_runtime_settings_view(request):
    cfg = AgentRuntimeConfig.load()
    if request.method == "GET":
        if cfg.auto_cleanup_enabled and agent_runtime.next_cleanup_run() is None:
            agent_runtime.sync_cleanup_schedule(cfg)
        return Response(
            {
                "config": _serialize_config(cfg),
                "storage": agent_runtime.inspect_agent_storage(cfg),
                "cli_specs": agent_runtime.serialize_cli_specs(),
                "enforcement": agent_runtime.agent_enforcement(cfg),
            }
        )

    if not can_manage_ai_settings(request.user):
        return Response({"detail": "Staff permission is required to manage AI settings."}, status=status.HTTP_403_FORBIDDEN)

    data = request.data or {}
    if "allow_scratch_file_tools" in data:
        cfg.allow_scratch_file_tools = bool(data["allow_scratch_file_tools"])
    if "allow_web_search" in data:
        cfg.allow_web_search = bool(data["allow_web_search"])
    if "persist_cli_sessions" in data:
        cfg.persist_cli_sessions = bool(data["persist_cli_sessions"])
    if "auto_cleanup_enabled" in data:
        cfg.auto_cleanup_enabled = bool(data["auto_cleanup_enabled"])
    if "retention_days" in data:
        try:
            days = int(data["retention_days"])
        except (TypeError, ValueError):
            return Response({"detail": "retention_days must be an integer."}, status=status.HTTP_400_BAD_REQUEST)
        if days < 1 or days > 365:
            return Response({"detail": "retention_days must be between 1 and 365."}, status=status.HTTP_400_BAD_REQUEST)
        cfg.retention_days = days
    if "max_storage_mb" in data:
        try:
            cap = int(data["max_storage_mb"])
        except (TypeError, ValueError):
            return Response({"detail": "max_storage_mb must be an integer."}, status=status.HTTP_400_BAD_REQUEST)
        if cap < 50 or cap > 50000:
            return Response(
                {"detail": "max_storage_mb must be between 50 and 50000."}, status=status.HTTP_400_BAD_REQUEST
            )
        cfg.max_storage_mb = cap
    if "keep_previous_versions" in data:
        try:
            keep = int(data["keep_previous_versions"])
        except (TypeError, ValueError):
            return Response(
                {"detail": "keep_previous_versions must be an integer."}, status=status.HTTP_400_BAD_REQUEST
            )
        if keep < 0 or keep > 5:
            return Response(
                {"detail": "keep_previous_versions must be between 0 and 5."}, status=status.HTTP_400_BAD_REQUEST
            )
        cfg.keep_previous_versions = keep

    cfg.save()
    audit.record(request.user, actions.SETTINGS_AI, target=("setting", "ai_agents", "AI agents"),
                 detail={"change": "agents", "fields": sorted(k for k in data if k in _serialize_config(cfg))})
    agent_runtime.sync_cleanup_schedule(cfg)
    return Response(
        {
            "config": _serialize_config(cfg),
            "storage": agent_runtime.inspect_agent_storage(cfg),
            "cli_specs": agent_runtime.serialize_cli_specs(),
            "enforcement": agent_runtime.agent_enforcement(cfg),
        }
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def agent_runtime_cleanup_view(request):
    if not can_manage_ai_settings(request.user):
        return Response({"detail": "Staff permission is required to manage AI settings."}, status=status.HTTP_403_FORBIDDEN)
    scope = str((request.data or {}).get("scope") or "").strip()
    if scope not in agent_runtime.CLEANUP_SCOPES:
        return Response(
            {"detail": "scope must be one of scratch_and_caches, transcripts, old_versions, or auto_policy."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    cfg = AgentRuntimeConfig.load()
    result = agent_runtime.cleanup_agent_storage(scope, cfg=cfg)
    audit.record(
        request.user,
        actions.SETTINGS_AI,
        target=("setting", "ai_agents_cleanup", "AI agent storage"),
        detail={"change": "cleanup", "scope": scope, "freed_bytes": result["freed_bytes"], "removed": result["removed_count"]},
    )
    return Response(
        {
            **result,
            "config": _serialize_config(cfg),
            "storage": agent_runtime.inspect_agent_storage(cfg),
        }
    )
