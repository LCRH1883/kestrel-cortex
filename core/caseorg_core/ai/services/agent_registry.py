"""Declarative registry and binary detection for managed AI agent CLIs."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from caseorg_core.ai.models import AgentRuntimeConfig

from . import agent_installer, agent_launch, gemini_cli, key_store, model_catalog


@dataclass(frozen=True)
class AgentRegistryEntry:
    id: str
    display_name: str
    binary_name: str
    provider_name: str
    docs_url: str
    pinned_version: str
    env_api_key_name: str


AGENT_REGISTRY: dict[str, AgentRegistryEntry] = {
    "claude": AgentRegistryEntry(
        id="claude",
        display_name="Claude Code",
        binary_name="claude",
        provider_name="Anthropic",
        docs_url="https://docs.anthropic.com/en/docs/claude-code",
        pinned_version="2.0.0",
        env_api_key_name="ANTHROPIC_API_KEY",
    ),
    "codex": AgentRegistryEntry(
        id="codex",
        display_name="Codex CLI",
        binary_name="codex",
        provider_name="OpenAI",
        docs_url="https://github.com/openai/codex",
        pinned_version="0.28.0",
        env_api_key_name="OPENAI_API_KEY",
    ),
    "gemini": AgentRegistryEntry(
        id="gemini",
        display_name="Gemini CLI",
        binary_name="gemini",
        provider_name="Google",
        docs_url="https://github.com/google-gemini/gemini-cli",
        pinned_version=gemini_cli.VERSION,
        env_api_key_name="GEMINI_API_KEY",
    ),
}

AGENT_IDS: tuple[str, ...] = tuple(AGENT_REGISTRY.keys())


def get_agent_entry(agent_id: str) -> AgentRegistryEntry | None:
    return AGENT_REGISTRY.get((agent_id or "").strip().lower())


def detect_agent_binary(agent_id: str) -> Path | None:
    """Locate the CLI binary: check managed AGENT_DATA_DIR/<agent_id>/versions first, then PATH."""
    entry = get_agent_entry(agent_id)
    if entry is None:
        return None

    managed, _ver = agent_installer.detect_managed_binary(entry.id)
    if managed is not None:
        return managed

    return system_binary(entry)


def system_binary(entry: AgentRegistryEntry) -> Path | None:
    """A copy the person installed outside the app."""
    found = gemini_cli.system_copy() if entry.id == gemini_cli.AGENT_ID else shutil.which(entry.binary_name)
    return Path(found).resolve() if found else None


def has_api_key(agent_id: str) -> bool:
    """True if the agent has a key in its environment variable or in the keychain (never returns the value)."""
    entry = get_agent_entry(agent_id)
    return entry is not None and key_state(entry)["source"] is not None


def key_state(entry: AgentRegistryEntry) -> dict[str, Any]:
    return key_store.state(key_store.agent_slot(entry.id), entry.env_api_key_name)


def agent_registry_status(cfg: AgentRuntimeConfig | None = None) -> list[dict[str, Any]]:
    """Return per-agent availability, managed install status, auth status, and enforcement."""
    policy = cfg or AgentRuntimeConfig.load()
    rows: list[dict[str, Any]] = []
    for entry in AGENT_REGISTRY.values():
        managed_bin, installed_version = agent_installer.detect_managed_binary(entry.id)
        if managed_bin is not None:
            binary = managed_bin
            binary_source = "managed"
        else:
            binary = system_binary(entry)
            binary_source = "system" if binary is not None else None
        case_only = agent_launch.enforcement(entry.id, file_tools=False)
        files = agent_launch.enforcement(entry.id, file_tools=True) if policy.allow_scratch_file_tools else None
        auth = agent_installer.check_auth_status(entry.id)
        key = key_state(entry)
        catalog = model_catalog.AGENT_MODEL_CATALOG.get(entry.id, {})
        rows.append(
            {
                "id": entry.id,
                "display_name": entry.display_name,
                "binary_name": entry.binary_name,
                "provider_name": entry.provider_name,
                "docs_url": entry.docs_url,
                "pinned_version": entry.pinned_version,
                "env_api_key_name": entry.env_api_key_name,
                "models": list(catalog.get("models", ())),
                "supports_reasoning": bool(catalog.get("supports_reasoning", False)),
                "reasoning_efforts": list(catalog.get("reasoning_efforts", ())),
                "supports_fast": bool(catalog.get("supports_fast", False)),
                "fast_models": list(catalog.get("fast_models", ())),
                "fast_label": str(catalog.get("fast_label", "")),
                "available": binary is not None,
                "binary_path": str(binary) if binary is not None else None,
                "binary_source": binary_source,
                "managed_installed": managed_bin is not None,
                "installed_version": installed_version,
                "system_version": gemini_cli.system_version(binary)
                if binary_source == "system" and entry.id == gemini_cli.AGENT_ID else None,
                # Gemini CLI comes at the one version this release of the app was tested with; the others follow
                # their maker's latest release, which is only known after asking.
                "up_to_date": installed_version == entry.pinned_version if entry.id == gemini_cli.AGENT_ID else None,
                "can_sign_in": agent_installer.can_install_in_app(entry.id) and entry.id != gemini_cli.AGENT_ID,
                "kept_versions": agent_installer.kept_versions(entry.id),
                "can_install_in_app": agent_installer.can_install_in_app(entry.id),
                "install_state": agent_installer.get_install_state(entry.id),
                "has_api_key": key["source"] is not None,
                "key": key,
                "auth": auth,
                "login_session": agent_installer.get_login_session(entry.id),
                "enforcement": {
                    "case_tools_only": {
                        "enforced": case_only.enforced,
                        "enforced_by": case_only.enforced_by,
                        "detail": case_only.detail,
                    },
                    "scratch_file_tools": None
                    if files is None
                    else {
                        "enforced": files.enforced,
                        "enforced_by": files.enforced_by,
                        "detail": files.detail,
                    },
                },
            }
        )
    return rows
