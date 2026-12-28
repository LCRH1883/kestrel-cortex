"""Google's Gemini CLI as an app-managed agent: install at a tested version, start it confined, read its output.

One version folder holds everything that version needs, so going back to an earlier one also goes back to its Node::

    AGENT_DATA_DIR/gemini/versions/0.74.1/gemini          starter script
                                          node/bin/node   the app's own Node.js (``managed_node``)
                                          cli/bundle/…    the published npm package, unpacked

The npm package is a complete bundle, so it is downloaded as one file and npm is never run. Its optional native parts
(a terminal and a password store) are left out; a run in the background uses neither.

Google ended sign-in with a personal Google account for this program on 2026-06-18, so it works with an API key.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from caseorg_core.platform import processes

from . import managed_node

AGENT_ID = "gemini"
VERSION = "0.74.1"
PACKAGE_URL = f"https://registry.npmjs.org/@google/gemini-cli/-/gemini-cli-{VERSION}.tgz"
# SHA-256 of the file whose SHA-512 the npm registry publishes for this version
# (sha512-QeBEtT+qh/1nqv+MxV6gGlGNzitJ0X5B2cy77vmAz35vlcwxYYGua1H7KsSn38MUsEceL7IqV7Ok/kgoAb/ZJg==).
PACKAGE_SHA256 = "12d15ca4ec5e94022ef7a82ea18328beb3c785d3cdb5fc1c42504f84bf2ae412"
ENTRY = "bundle/gemini.js"
CHECK_SECONDS = 60
NO_SIGN_IN = ("Google no longer lets this program sign in with a personal Google account. "
              "Add a Gemini API key with the API key button instead.")

_STARTER = """#!/bin/sh
# Written by Cortex Case: starts this copy of Gemini CLI with the Node.js beside it.
here=${0%/*}
unset NODE_OPTIONS NODE_PATH
exec "$here/node/bin/node" "$here/cli/bundle/gemini.js" "$@"
"""

# Names in Gemini CLI 0.74.1. The list is an allow-list: a tool a later version adds stays off.
CASE_TOOLS = "mcp_cortex_*"
FILE_TOOLS = ("read_file", "write_file", "replace", "glob", "grep_search", "list_directory")
WEB_SEARCH = "google_web_search"

_LIKELY_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.npm-global/bin", "~/.local/bin", "~/.volta/bin",
                   "~/.bun/bin")


# ------------------------------------------------------------------ install


def stage(stage_dir: Path, progress) -> tuple[str, Path]:
    """Download, check, unpack and try the pinned version inside ``stage_dir``; returns its version and folder."""
    from . import agent_installer

    platform_info = agent_installer._platform_info()
    folder = stage_dir / "version"
    folder.mkdir()
    try:
        progress(f"Downloading Node.js v{managed_node.VERSION}, which Gemini CLI needs…")
        managed_node.fetch(stage_dir, folder / "node", platform_info, agent_installer._http_download_file)
        progress(f"Downloading Gemini CLI v{VERSION}…")
        package = stage_dir / "gemini-cli.tgz"
        agent_installer._http_download_file(PACKAGE_URL, package, expected_sha256=PACKAGE_SHA256)
        progress(f"Unpacking Gemini CLI v{VERSION}…")
        managed_node.unpack(package, folder / "cli")
        package.unlink()
    except managed_node.UnsafeArchive as exc:
        raise agent_installer.AgentInstallError(str(exc)) from None
    if not (folder / "cli" / ENTRY).is_file():
        raise agent_installer.AgentInstallError("The Gemini CLI download did not contain the expected program.")
    starter = folder / AGENT_ID
    starter.write_text(_STARTER, encoding="utf-8")
    os.chmod(starter, 0o755)
    progress("Checking that it starts…")
    _check_it_starts(starter, stage_dir)
    return VERSION, folder


def _check_it_starts(starter: Path, work: Path) -> None:
    """``--version`` only: it opens no case data and contacts nobody."""
    from . import agent_installer

    home = work / "check-home"
    home.mkdir()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "GEMINI_CLI_HOME": str(home), "TMPDIR": str(home),
           "GEMINI_CLI_NO_RELAUNCH": "true", "GEMINI_SANDBOX": "false", "NO_COLOR": "1"}
    try:
        done = processes.run([str(starter), "--version"], env=env, cwd=str(home), capture_output=True, text=True,
                             timeout=CHECK_SECONDS)
        lines = done.stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        lines = []
    if VERSION not in lines:
        raise agent_installer.AgentInstallError(
            "Gemini CLI was downloaded but does not start on this computer. The version in use was not changed.")


def reuse_installed() -> dict[str, Any] | None:
    """Switch to the pinned version if it is already here, so a run that uses it is not disturbed."""
    from . import agent_installer

    in_use = agent_installer.detect_managed_binary(AGENT_ID)[1]
    if VERSION != in_use and VERSION not in agent_installer.kept_versions(AGENT_ID):
        return None
    agent_installer._point_current_at(agent_installer._versions_dir(AGENT_ID), VERSION)
    agent_installer.invalidate_auth_cache(AGENT_ID)
    return agent_installer._set_install_state(
        AGENT_ID, {"status": "installed", "message": f"Using v{VERSION}.", "version": VERSION})


# ------------------------------------------------------------------ a copy the person installed


def system_copy() -> Path | None:
    """The starter of a copy installed outside the app. A desktop app gets a short PATH, so usual folders count too."""
    found = shutil.which(AGENT_ID)
    if found:
        return Path(found)
    folders = [Path(name).expanduser() for name in _LIKELY_FOLDERS]
    folders += sorted(Path("~/.nvm/versions/node").expanduser().glob("*/bin"), reverse=True)
    for folder in folders:
        candidate = folder / AGENT_ID
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def system_version(program: Path) -> str | None:
    """Read from its package.json; the program is not started."""
    for folder in list(program.resolve().parents)[:4]:
        try:
            data = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("name") == "@google/gemini-cli":
            return str(data.get("version") or "")[:40] or None
    return None


# ------------------------------------------------------------------ one run


def prepare_run(env: dict[str, str], tmp_dir: Path, *, file_tools: bool, web_search: bool, mcp_url: str | None,
                mcp_token_env_var: str, max_turns: int | None) -> Path:
    """Write this run's settings and point ``env`` at them; returns the settings file.

    They are *user* settings in a home folder made for the run. Gemini CLI skips a system settings file that is not
    owned by root, without stopping, so restrictions written there would silently not apply.
    """
    home = tmp_dir / "gemini-home"
    folder = home / ".gemini"
    folder.mkdir(parents=True, exist_ok=True)
    allowed = [CASE_TOOLS, *(FILE_TOOLS if file_tools else ()), *((WEB_SEARCH,) if web_search else ())]
    body: dict[str, Any] = {
        "general": {"enableAutoUpdate": False, "enableAutoUpdateNotification": False, "maxAttempts": 3},
        "privacy": {"usageStatisticsEnabled": False},
        "telemetry": {"enabled": False},
        "security": {"folderTrust": {"enabled": False}, "auth": {"selectedType": "gemini-api-key"}},
        "tools": {"core": allowed, "sandbox": False},
        "skills": {"enabled": False},
        "hooksConfig": {"enabled": False},
        "experimental": {"enableAgents": False},
        "admin": {"extensions": {"enabled": False}},
        "ide": {"enabled": False},
        "mcp": {"allowed": ["cortex"]},
    }
    if max_turns is not None and int(max_turns) > 0:
        body["model"] = {"maxSessionTurns": int(max_turns)}
    if mcp_url:
        # "trust" skips a question nobody could answer in a background run; without it every case tool is refused.
        # What the tools may read or propose is decided by the app's own /mcp checks, not here.
        body["mcpServers"] = {"cortex": {
            "httpUrl": mcp_url, "trust": True, "headers": {"Authorization": f"Bearer ${{{mcp_token_env_var}}}"}}}
    path = folder / "settings.json"
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    os.chmod(path, 0o600)
    env.update({
        "GEMINI_CLI_HOME": str(home),
        # Not there on purpose: keeps settings meant for another copy on this computer out of the run.
        "GEMINI_CLI_SYSTEM_SETTINGS_PATH": str(home / "no-system-settings.json"),
        "GEMINI_CLI_SYSTEM_DEFAULTS_PATH": str(home / "no-system-defaults.json"),
        # Its own --sandbox needs docker or podman; the app's sandbox replaces it.
        "GEMINI_SANDBOX": "false",
        "GEMINI_CLI_NO_RELAUNCH": "true",  # one process, so stopping the run stops all of it
        "NO_COLOR": "1",
    })
    return path


def path_with_system_copy(path: str) -> str:
    """A copy installed with npm looks for ``node`` on PATH, which is normally in the same folder as the copy."""
    copy = system_copy()
    return path if copy is None or str(copy.parent) in path.split(os.pathsep) else f"{path}{os.pathsep}{copy.parent}"


def event(data: dict[str, Any]) -> dict[str, Any] | None:
    """One line of its output in the shape ``agent_runner`` reads, or None for the echo of the request itself."""
    kind = data.get("type")
    if kind == "message" and data.get("role") == "user":
        return None
    if kind == "result" and data.get("status") == "error":
        error = data.get("error")
        message = str(error.get("message") or "") if isinstance(error, dict) else ""
        message = message.strip().removeprefix("[API Error:").removesuffix("]").strip()
        if "fetch failed" in message:
            message = "Gemini CLI could not reach Google. Check the internet connection."
        return {**data, "type": "error", "message": message or "Gemini CLI stopped with an error."}
    return data


def answer_so_far(answer: str, parsed: dict[str, Any]) -> str:
    """The reply arrives in pieces. Text before a tool call is a remark on the way, not the answer."""
    payload = parsed["payload"]
    if parsed["kind"] == "tool_call":
        return ""
    if payload.get("type") == "message" and payload.get("role") == "assistant":
        piece = str(payload.get("content") or "")
        return answer + piece if payload.get("delta") else piece
    return answer
