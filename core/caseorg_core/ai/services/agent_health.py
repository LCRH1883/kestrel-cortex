"""One Health row per AI agent program: version, where it is, whether a key is set, and the last run that worked.

No agent program is started for this, so the Health screen stays quick. Agents are optional: one that is not
installed does not make the app unhealthy.
"""

from __future__ import annotations

import sys
from typing import Any

from caseorg_core.ai.models import AgentRun

from . import agent_installer, agent_launch, agent_registry, gemini_cli


def agent_checks() -> dict[str, dict[str, Any]]:
    return {f"agent_{entry.id}": _row(entry) for entry in agent_registry.AGENT_REGISTRY.values()}


def _row(entry: agent_registry.AgentRegistryEntry) -> dict[str, Any]:
    row: dict[str, Any] = {"ok": True, "optional": True, "status": "ok", "path": None, "version": None}
    if sys.platform == "win32":
        return {**row, "status": "not_checked", "detail": agent_launch.WINDOWS_REFUSED}
    binary, version = agent_installer.detect_managed_binary(entry.id)
    managed = binary is not None
    if binary is None:
        binary = agent_registry.system_binary(entry)
        if binary is None:
            return {**row, "status": "not_checked", "detail": "Not installed (optional). Add it in Settings, under "
                                                              "Command-line agents."}
        version = gemini_cli.system_version(binary) if entry.id == gemini_cli.AGENT_ID else None
    row |= {"path": str(binary), "version": version}
    parts = [f"Version {version}" if version else "Version not known",
             "installed in the app" if managed else "a copy you installed yourself", str(binary)]
    if managed and entry.id == gemini_cli.AGENT_ID and version != gemini_cli.VERSION:
        parts.append(f"version {gemini_cli.VERSION} can be installed in Settings")
    has_key = agent_registry.has_api_key(entry.id)
    if has_key:
        parts.append("API key set")
    last = (AgentRun.objects.filter(agent_id=entry.id, status=AgentRun.Status.COMPLETED)
            .order_by("-finished_at").values_list("finished_at", flat=True).first())
    parts.append(f"last run that finished: {last:%Y-%m-%d %H:%M} UTC" if last else "no finished run yet")
    problem = ""
    if entry.id == gemini_cli.AGENT_ID and not has_key:
        problem = "No API key is set, so it cannot run. Add one in Settings, under Command-line agents."
    confinement = agent_launch.enforcement(entry.id, file_tools=False)
    if not confinement.enforced:
        problem = confinement.detail
    detail = "; ".join(parts)
    if problem:
        return {**row, "ok": False, "status": "warn", "detail": f"{problem} {detail}"}
    return {**row, "detail": detail}
