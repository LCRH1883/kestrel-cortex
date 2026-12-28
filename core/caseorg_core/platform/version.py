"""App version, edition and database schema state.

``apps/legal/VERSION`` is the single source of the app version. Release tooling bumps it; nothing else
should hard-code a version. ``schema_state()`` compares the migrations Django knows (on disk) with the
ones recorded in the database, so callers can tell whether the database is up to date, needs an
upgrade, or was last used by a newer version of the app.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from django.db import connection

API_VERSION = 1
SYNC_PROTOCOL = 2  # atomic snapshots require both ends to understand the new wire format

_VERSION_FILE = Path(os.environ.get("CASEORG_VERSION_FILE", str(Path(__file__).resolve().parents[3] / "apps" / "legal" / "VERSION")))


def _read_version() -> str:
    try:
        text = _VERSION_FILE.read_text(encoding="utf-8").strip()
        if text:
            return text
    except OSError:
        pass
    return os.environ.get("CASEORG_VERSION", "").strip() or "0.0.0"


APP_VERSION = _read_version()
EDITION = os.environ.get("CASEORG_EDITION") or os.environ.get("CASEORG_MODE") or "server"
GIT_COMMIT = os.environ.get("GIT_COMMIT", "unknown")

UP_TO_DATE = "up_to_date"
NEEDS_UPGRADE = "needs_upgrade"
NEWER_DATABASE = "newer_database"


def fingerprint(applied: list[str]) -> str:
    digest = hashlib.sha256("\n".join(sorted(applied)).encode()).hexdigest()[:6]
    return f"s-{len(applied)}-{digest}"


def schema_state(conn=None) -> dict:
    """Compare migrations on disk with those applied in the database.

    ``unknown`` lists migrations recorded in the database that this code does not have: the
    database was used by a newer version. ``unapplied`` lists migrations this code needs.
    """
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.recorder import MigrationRecorder

    conn = conn or connection
    if MigrationRecorder(conn).has_table():
        executor = MigrationExecutor(conn)
        loader = executor.loader
        applied_keys = set(loader.applied_migrations)
        known = set(loader.graph.nodes)
        plan = executor.migration_plan(loader.graph.leaf_nodes())
        unapplied = [f"{m.app_label}.{m.name}" for m, backwards in plan if not backwards]
    else:
        from django.db.migrations.loader import MigrationLoader

        loader = MigrationLoader(None, ignore_no_migrations=True)
        applied_keys = set()
        known = set(loader.graph.nodes)
        unapplied = [f"{app}.{name}" for app, name in sorted(loader.graph.nodes)]

    applied = sorted(f"{app}.{name}" for app, name in applied_keys)
    unknown = sorted(f"{app}.{name}" for app, name in applied_keys - known)
    if unknown:
        status = NEWER_DATABASE
    elif unapplied:
        status = NEEDS_UPGRADE
    else:
        status = UP_TO_DATE
    return {
        "fingerprint": fingerprint(applied),
        "status": status,
        "applied_count": len(applied),
        "unapplied": unapplied,
        "unknown": unknown,
    }
