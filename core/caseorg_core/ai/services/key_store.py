"""AI provider keys saved by a person, in the computer's own password store (desktop app only): the login keychain on
a Mac, Credential Manager on Windows, the keyring on Linux.

Order of use: the environment variable, if it is set; then the saved key. A key is read only when a call or an agent
run starts. It is never stored in the database, a file, a log or an audit record, and never returned by the API.

The desktop app's own signed program talks to that store (``src-tauri/src/key_store.rs`` says why). It is asked with
one JSON line on standard input, so nothing is visible on a command line, and every request has a time limit.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from typing import Any

from django.conf import settings

from caseorg_core.platform import processes

log = logging.getLogger(__name__)

PLATFORM = sys.platform
HELPER_VAR = "CASEORG_KEY_STORE_HELPER"
TIME_LIMIT_S = 8.0
_NAMES_TTL_S = 30.0
MAX_KEY_LENGTH = 4096

# What the app sets on this system so that the helper reaches the signed-in person's own store.
_STORE_ENV = ("HOME", "USER", "LOGNAME", "TMPDIR", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
              "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP")

_MAC_MESSAGES = {
    "locked": "The Mac's login keychain is locked. Unlock it in Keychain Access, then try again.",
    "refused": "macOS would not open the saved key, as happens after an app update. To fix it, save the key again in Settings.",
    "timeout": "The Mac's keychain did not answer in time. Try again.",
    "": "The Mac's keychain could not be used. Restart Cortex Case and try again.",
}
_LINUX_MESSAGES = {
    "locked": "This computer's keyring is locked. Unlock it in your passwords app, then try again.",
    "unavailable": "This computer has no keyring to save a key in. Install a passwords app such as GNOME Keyring or "
                   "KWallet, or use an environment variable.",
    "timeout": "This computer's keyring did not answer in time. Try again.",
    "": "This computer's keyring could not be used. Restart Cortex Case and try again.",
}
_WINDOWS_MESSAGES = {
    "timeout": "Windows Credential Manager did not answer in time. Try again.",
    "": "Windows Credential Manager could not be used. Restart Cortex Case and try again.",
}

_lock = threading.Lock()
_names: tuple[float, frozenset[str], str] | None = None  # when read, names with a saved key, problem


class KeyStoreError(Exception):
    """A plain message for the person. Never contains a key."""


def place() -> str:
    """Where saved keys are on this computer, in words that finish "A key is saved in …"."""
    return {"darwin": "this Mac's keychain", "win32": "Windows Credential Manager"}.get(
        PLATFORM, "this computer's keyring")


def _message(problem: str) -> str:
    known = {"darwin": _MAC_MESSAGES, "win32": _WINDOWS_MESSAGES}.get(PLATFORM, _LINUX_MESSAGES)
    return known.get(problem, known[""])


def provider_slot(env_name: str) -> str:
    """Profiles that name the same key share it, as they share an environment variable."""
    return f"provider:{env_name}" if env_name else ""


def agent_slot(agent_id: str) -> str:
    return f"agent:{agent_id}"


def available() -> bool:
    return settings.CASEORG_MODE == "desktop" and bool(os.environ.get(HELPER_VAR))


def why_not() -> str:
    if available():
        return ""
    if settings.CASEORG_MODE != "desktop":
        return "The server edition reads keys from environment variables only. A key cannot be saved here."
    return "Saving a key works only in the installed Cortex Case app. Use an environment variable here."


def _ask(request: dict[str, str]) -> dict[str, Any]:
    if not available():
        raise KeyStoreError(why_not())
    env = {name: os.environ[name] for name in _STORE_ENV if name in os.environ}
    env["DATA_DIR"] = str(settings.DATA_DIR or "")
    problem = ""
    answer: dict[str, Any] = {}
    # Errors are raised outside the except blocks: a traceback must not carry the request or the answer.
    try:
        done = processes.run([os.environ[HELPER_VAR], "--key-store"], input=json.dumps(request), env=env,
                              capture_output=True, text=True, timeout=TIME_LIMIT_S)
        answer = json.loads(done.stdout)
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            problem = str(answer.get("error") or "failed") if isinstance(answer, dict) else "failed"
    except subprocess.TimeoutExpired:
        problem = "timeout"
    except (OSError, ValueError):
        problem = "failed"
    if problem:
        log.warning("Saved key request %s did not succeed: %s", request["op"], problem)
        raise KeyStoreError(_message(problem))
    return answer


def _saved_names() -> tuple[frozenset[str], str]:
    global _names
    with _lock:
        if _names and time.monotonic() - _names[0] < _NAMES_TTL_S:
            return _names[1], _names[2]
    try:
        found, problem = frozenset(_ask({"op": "list"}).get("names") or ()), ""
    except KeyStoreError as exc:
        found, problem = frozenset(), str(exc)
    with _lock:
        _names = (time.monotonic(), found, problem)
    return found, problem


def forget_cached_names() -> None:
    global _names
    with _lock:
        _names = None


def _from_environment(env_name: str) -> str:
    return os.environ.get(env_name, "").strip() if env_name else ""


def resolve(slot: str, env_name: str) -> tuple[str, str]:
    """``(key, "environment" | "saved" | "")`` for a call that is about to start. Raises if a saved key won't open."""
    key = _from_environment(env_name)
    if key:
        return key, "environment"
    if slot and available():
        key = str(_ask({"op": "get", "name": slot}).get("key") or "")
        if key:
            return key, "saved"
    return "", ""


def state(slot: str, env_name: str) -> dict[str, Any]:
    """What the settings screen shows: whether there is a key and where, never the key."""
    can_save = bool(slot) and available()
    names, problem = _saved_names() if can_save else (frozenset(), "")
    saved = slot in names
    source = "environment" if _from_environment(env_name) else "saved" if saved else None
    return {"source": source, "saved": saved, "env_name": env_name, "can_save": can_save, "why_not": why_not(),
            "problem": problem, "place": place(), "save_again_after_update": PLATFORM == "darwin"}


def save(slot: str, key: str) -> None:
    key = key.strip()
    if not key:
        raise KeyStoreError("Paste a key first.")
    if len(key) > MAX_KEY_LENGTH or not key.isascii() or not key.isprintable() or " " in key:
        raise KeyStoreError("That does not look like a key. Copy it again, without spaces or line breaks.")
    try:
        _ask({"op": "set", "name": slot, "key": key})
    finally:
        forget_cached_names()


def remove(slot: str) -> None:
    try:
        _ask({"op": "remove", "name": slot})
    finally:
        forget_cached_names()
