"""Settings → Diagnostics → Copy report: plain text a person can send to someone who helps them.

It is put together from a fixed list of facts (versions, counts, times, address patterns, error classes and code lines).
Every value is a number, a date, a word from a list in the code, or matches a strict shape; anything else is left out or
shown as "other". It is never made by cleaning up a log, because an error message or a restart's own words can hold a
name, a file name or an address.
"""

from __future__ import annotations

import platform as system
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.urls import Resolver404, resolve

from . import resilience, version

ERRORS = 50
RESTARTS = 50
CONFLICTS = 200
LOG_LINES = 4000

KINDS = {"server_error": "something went wrong", "database_unavailable": "database not answering"}
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
# What the desktop app writes in its log after "[watchdog]" (supervisor/watchdog.rs), by how the line starts.
RESTART_REASONS = (
    "Could not read the desktop secrets", "Could not restart the database", "Could not restart the local server",
    "Could not restart the background worker", "The database stopped", "The database is running again",
    "The database is not answering", "The local server stopped", "The local server is running again",
    "The background worker stopped", "Restarting all services",
)
SIGNAL = re.compile(r"\b(SIGKILL|SIGTERM|SIGSEGV|SIGABRT|SIGBUS|SIGILL|SIGINT)\b")
STEPS = {"locked", "mail", "mailbox", "ocr", "open", "parse", "render", "sections", "source_missing", "spreadsheet", "text",
         "unexpected", "unsupported", "vendor_format", "verify", "volume_offline", "workbook", "workbook_review", "worker"}
REFERENCE = re.compile(r"E-\d{8}-[0-9a-f]{6}")
CLASS = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,60}")
WHERE = re.compile(r"(caseorg_core|caseorg_legal)(/[a-z0-9_]+)+\.py:\d{1,6}")
ROUTE = re.compile(r"(api|mcp)[A-Za-z0-9_/<>:.-]*")


def restarts(limit: int = RESTARTS) -> list[dict]:
    """What the desktop app started again by itself, newest first, in its log's own words (for the screen)."""
    data_dir = getattr(settings, "DATA_DIR", None)
    if not data_dir:
        return []
    try:
        text = (Path(data_dir) / "logs" / "desktop.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in reversed(text.splitlines()[-LOG_LINES:]):
        if "[watchdog]" in line:
            at, _, words = line.partition("] ")
            out.append({"at": at.lstrip("["), "text": words.replace("[watchdog] ", "", 1)})
            if len(out) >= limit:
                break
    return out


def _time(value) -> str:
    try:
        at = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return "unknown time"
    return f"{at.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S}"


def _matching(pattern: re.Pattern, value, otherwise: str) -> str:
    return value if isinstance(value, str) and pattern.fullmatch(value) else otherwise


def address_pattern(path) -> str:
    """"/api/proceedings/C1/evidence" as "/api/proceedings/<code>/evidence": the route in the code, never the address."""
    try:
        route = resolve(str(path)).route
    except Resolver404:
        return "unknown address"
    if not ROUTE.fullmatch(route):
        return "a page of the app"
    return "/" + re.sub(r"<(?:\w+:)?(\w+)>", r"<\1>", route)


def _error_line(entry) -> str:
    entry = entry if isinstance(entry, dict) else {}
    method = entry.get("method")
    parts = [
        _time(entry.get("at")), _matching(REFERENCE, entry.get("reference"), "no reference"),
        KINDS.get(str(entry.get("kind")), "other"), f"{method if method in METHODS else 'other'} {address_pattern(entry.get('path'))}",
        _matching(CLASS, entry.get("error"), "unknown error"), _matching(WHERE, entry.get("where"), "outside the app's code"),
    ]
    return " | ".join(parts)


def _restart_line(entry: dict) -> str:
    reason = next((r for r in RESTART_REASONS if entry["text"].startswith(r)), "Other")
    signal = SIGNAL.search(entry["text"])
    return f"{_time(entry['at'])} | {reason}" + (f" ({signal[1]})" if signal else "")


def _app() -> list[str]:
    commit = _matching(re.compile(r"[0-9a-f]{7,40}"), version.GIT_COMMIT, "unknown")
    name = "macOS" if system.system() == "Darwin" else system.system()
    release = system.mac_ver()[0] or system.release()
    return [f"Version: {version.APP_VERSION} ({version.EDITION} edition, build {commit[:12]})",
            f"System: {name} {release}, {system.machine()}, Python {system.python_version()}"]


def _database() -> list[str]:
    try:
        state = version.schema_state()
        number = connection.pg_version
    except Exception:  # noqa: BLE001 - the report must also work while the database is away
        return ["Not answering"]
    return [f"Answering, PostgreSQL {number // 10000}.{number % 10000}",
            f"Schema: {state['status'].replace('_', ' ')}, {state['fingerprint']}, {len(state['unapplied'])} waiting, "
            f"{len(state['unknown'])} from a newer version"]


def _file_problems() -> list[str]:
    from caseorg_core.documents import file_problems

    return [f"{status.replace('_', ' ')}, step {step if step in STEPS else 'other'}: {n}"
            for (status, step), n in sorted(file_problems.counts().items())] or ["None"]


def _sync() -> list[str]:
    from caseorg_core.sync import conflicts
    from caseorg_core.sync.models import SyncConflict, SyncPeer

    peer = SyncPeer.objects.filter(pk=1).first()
    if peer is None:
        lines = ["Not connected to a server"]
    else:
        lines = [f"State: {peer.get_status_display()}, protocol {version.SYNC_PROTOCOL}",
                 f"Last synced: {_time(peer.last_synced_at) if peer.last_synced_at else 'never'}"]
    waiting = SyncConflict.objects.filter(status=SyncConflict.Status.PENDING)
    kinds = Counter(conflicts.describe(c)["kind"] for c in waiting.order_by("id")[:CONFLICTS])
    return lines + ([f"Conflicts, {kind.replace('_', ' ')}: {n}" for kind, n in sorted(kinds.items())] or ["Conflicts: none"])


def _backup() -> list[str]:
    from .models import BackupRecord, BackupSchedule

    last = BackupRecord.objects.order_by("-created_at", "-id").first()
    plan = BackupSchedule.objects.filter(pk=1).first()
    return [f"Last: {_time(last.created_at)}, {last.get_status_display().lower()}" if last else "Last: none",
            f"Automatic: {plan.get_frequency_display().lower() if plan and plan.enabled else 'off'}"]


def _section(title: str, lines) -> list[str]:
    try:
        found = lines()
    except Exception:  # noqa: BLE001 - one part that cannot be read never hides the rest, nor says why
        found = ["Could not be read"]
    return ["", title, *(f"  {line}" for line in found)]


def build() -> str:
    out = ["Cortex Case diagnostics report", f"Made: {_time(datetime.now(timezone.utc))}. All times are UTC."]
    for title, lines in (
        ("App", _app), ("Database", _database),
        ("Errors, newest first", lambda: [_error_line(e) for e in resilience.recent(ERRORS)] or ["None"]),
        ("Restarts, newest first", lambda: [_restart_line(r) for r in restarts()] or ["None"]),
        ("Files with a problem", _file_problems), ("Sync", _sync), ("Backups", _backup),
    ):
        out += _section(title, lines)
    return "\n".join(out) + "\n"
