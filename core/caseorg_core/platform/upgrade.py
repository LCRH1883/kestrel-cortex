"""Upgrade the database to this app version, only when needed, behind a restore point.

Used by ``manage.py upgrade`` in every edition: the server's one-shot ``migrate`` service and,
later, the desktop shell before it starts the server. Steps:

1. Lock: one upgrade at a time (PostgreSQL advisory lock on a separate connection).
2. Guard: the database has migrations this code doesn't know → stop (it was used by a newer version).
3. Needed?: nothing unapplied → only ``createcachetable`` (idempotent) and return.
4. Restore point: ``pg_dump -Fc`` + manifest (versions, schema fingerprint, row counts, blob list).
   Skipped for an empty database (nothing to protect).
5. Migrate → createcachetable → hardening (only when ``POSTGRES_APP_USER`` is configured).
6. Verify: ``check``; row counts not lower than the restore point; vault files present with the
   recorded size.
7. Record an ``AppUpgrade`` row and ``result.json`` next to the restore point.

The restore point's dump is read back in full and its SHA-256 recorded, and every vault file must be
present, before anything is migrated. A ``PENDING`` marker sits in the restore point from just before
``migrate`` until the upgrade succeeds or is restored. If the process is killed or migration fails, the
next run finds the marker, keeps that pre-upgrade restore point (never a dump of the half-migrated
database, never pruned) and resumes: Django skips recorded migrations and PostgreSQL rolled back any
atomic migration that was cut off. ``upgrade --restore-pending`` puts the database back to that restore
point without manual SQL.

A migration or verification failure exits 6 and leaves the database stopped for review.
Only an isolated restore test explicitly opts in to replacing its synthetic database.
Vault files are never touched: they are content-addressed and write-once, so the manifest lists
them instead of copying them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone as dt_timezone
from io import StringIO
from pathlib import Path

import psycopg
from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.utils import timezone
from psycopg import sql

from caseorg_core.platform import processes, tools, version

# Exit codes (also used by the desktop shell and compose to decide what to show).
OK = 0
NEEDS_UPGRADE = 1  # only with --check
RESTORED = 2  # upgrade failed, database restored to the restore point
NEWER_DATABASE = 3  # database was used by a newer version; nothing changed
NOT_CHANGED = 4  # failed before anything changed
RESTORE_FAILED = 5  # the isolated restore test failed
UPGRADE_FAILED = 6  # preserve the database and backups for review

LOCK_KEY = 7_026_120_601  # arbitrary, fixed: "only one upgrade at a time"
KEEP_RESTORE_POINTS = 2
PENDING = "PENDING"  # marker file inside a restore point while its upgrade is unfinished

# Tables whose row counts may legitimately drop between runs (caches, queues, sessions).
VOLATILE_PREFIXES = ("django_q_", "django_session", "django_cache", "core_appupgrade")


class UpgradeError(Exception):
    """A step failed; the message is shown to the user."""


@dataclass
class Result:
    code: int
    status: str
    message: str
    from_version: str = ""
    to_version: str = version.APP_VERSION
    from_schema: str = ""
    to_schema: str = ""
    restore_point: str = ""
    steps: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "status": self.status,
            "message": self.message,
            "from_version": self.from_version,
            "to_version": self.to_version,
            "from_schema": self.from_schema,
            "to_schema": self.to_schema,
            "restore_point": self.restore_point,
            "steps": self.steps,
        }


# --------------------------------------------------------------------------- database helpers


def db_params() -> dict:
    s = connection.settings_dict
    return {
        "dbname": s["NAME"],
        "user": s.get("USER") or "",
        "password": s.get("PASSWORD") or "",
        "host": s.get("HOST") or "",
        "port": str(s.get("PORT") or ""),
    }


def _raw_connect(**overrides) -> psycopg.Connection:
    p = {k: v for k, v in {**db_params(), **overrides}.items() if v}
    return psycopg.connect(autocommit=True, **p)


def _pg_env() -> dict:
    env = dict(os.environ)
    password = db_params()["password"]
    if password:
        env["PGPASSWORD"] = password
    return env


def _pg_args() -> list[str]:
    p = db_params()
    args = []
    if p["host"]:
        args += ["-h", p["host"]]
    if p["port"]:
        args += ["-p", p["port"]]
    if p["user"]:
        args += ["-U", p["user"]]
    return args


def table_names(cur) -> list[str]:
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    return [r[0] for r in cur.fetchall()]


def row_counts() -> dict[str, int]:
    counts = {}
    with connection.cursor() as cur:
        for t in table_names(cur):
            cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("public", t)))
            counts[t] = cur.fetchone()[0]
    return counts


def _has_table(name: str) -> bool:
    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{name}"])
        return bool(cur.fetchone()[0])


def _schema_acl() -> dict:
    """Owner and ACL of the public schema, so a restore can put them back exactly."""
    with connection.cursor() as cur:
        cur.execute("SELECT nspowner::regrole::text, nspacl IS NULL FROM pg_namespace WHERE nspname = 'public'")
        owner, acl_is_null = cur.fetchone()
        grants = []
        if not acl_is_null:
            cur.execute(
                """
                SELECT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END, a.privilege_type
                FROM pg_namespace n, aclexplode(n.nspacl) a
                WHERE n.nspname = 'public' AND a.grantee <> n.nspowner
                ORDER BY 1, 2
                """
            )
            grants = [list(r) for r in cur.fetchall()]
    return {"owner": owner, "acl_is_null": acl_is_null, "grants": grants}


# --------------------------------------------------------------------------- steps


def last_version() -> str:
    if not _has_table("core_appupgrade"):
        return ""
    from caseorg_core.platform.models import AppUpgrade

    row = (
        AppUpgrade.objects.filter(status__in=[AppUpgrade.Status.OK, AppUpgrade.Status.SKIPPED])
        .order_by("-started_at", "-id")
        .first()
    )
    return row.to_version if row else ""


def restore_point_root() -> Path:
    configured = getattr(settings, "RESTORE_POINT_DIR", None)
    return Path(configured) if configured else Path(settings.VAULT_DIR) / "restore-points"


def check_disk_space(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with connection.cursor() as cur:
        cur.execute("SELECT pg_database_size(current_database())")
        db_bytes = cur.fetchone()[0]
    free = shutil.disk_usage(root).free
    needed = 2 * db_bytes + 100 * 1024 * 1024
    if free < needed:
        raise UpgradeError(
            f"Not enough free disk space for a safe upgrade: {free // 2**20} MB free, "
            f"{needed // 2**20} MB needed. Free some space and try again. Nothing was changed."
        )


def make_restore_point(from_version: str, state: dict) -> Path:
    try:
        pg_dump = tools.require("pg_dump")
        tools.require("pg_restore")  # needed to verify the dump; fail before writing anything
    except tools.ToolMissing as exc:
        raise UpgradeError(f"Could not create the restore point: {exc} Nothing was changed.") from exc
    root = restore_point_root()
    check_disk_space(root)
    stamp = datetime.now(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = root / f"{stamp}_{from_version or 'unknown'}_to_{version.APP_VERSION}"
    folder.mkdir(parents=True)
    dump = folder / "db.dump"
    proc = processes.run(
        [pg_dump, "-Fc", "--no-password", *_pg_args(), "-d", db_params()["dbname"], "-f", str(dump)],
        capture_output=True,
        text=True,
        env=_pg_env(),
    )
    if proc.returncode != 0:
        shutil.rmtree(folder, ignore_errors=True)
        tail = (proc.stderr.strip().splitlines() or ["no output"])[-1]
        raise UpgradeError(f"Could not create the restore point (pg_dump: {tail}). Nothing was changed.")

    try:
        verify_dump(dump)
        check_restore_tool(connection.pg_version)
    except UpgradeError:
        shutil.rmtree(folder, ignore_errors=True)
        raise

    blobs = []
    if _has_table("documents_blob"):
        with connection.cursor() as cur:
            cur.execute("SELECT sha256, size FROM documents_blob ORDER BY sha256")
            blobs = [{"sha256": s, "size": n} for s, n in cur.fetchall()]
    manifest = {
        "created_at": stamp,
        "from_version": from_version,
        "to_version": version.APP_VERSION,
        "schema_fingerprint": state["fingerprint"],
        "applied_migrations": state["applied_count"],
        "row_counts": row_counts(),
        "public_schema": _schema_acl(),
        "blobs": blobs,
        "db_dump_bytes": dump.stat().st_size,
        "db_dump_sha256": _sha256(dump),
    }
    try:
        check_vault_present()
    except UpgradeError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    prune_restore_points(root)
    return folder


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_restore_tool(server_version: int) -> None:
    """pg_restore 17 emits SET transaction_timeout even when reading a PostgreSQL 16 archive.

    A successful read to /dev/null cannot establish server compatibility. Check before
    migrating and again before a pending restore can replace the public schema.
    """
    version_line = tools.run_version("pg_restore") or ""
    match = re.search(r"\bpg_restore\s+\(PostgreSQL\)\s+(\d+)", version_line)
    major = server_version // 10000
    if not match or int(match[1]) != major:
        raise UpgradeError(f"Use PostgreSQL {major} pg_restore with this server. No schema change was started.")


def verify_dump(dump: Path, expected_sha256: str | None = None) -> None:
    """Read the whole dump back. ``pg_restore --list`` only reads the table of contents, so it accepts a
    truncated dump; writing the full restore script to /dev/null reads every data block."""
    if not dump.is_file() or dump.stat().st_size == 0:
        raise UpgradeError("The database backup is missing or empty. Nothing was changed.")
    if expected_sha256 and _sha256(dump) != expected_sha256:
        raise UpgradeError("The database backup does not match its recorded checksum.")
    proc = processes.run(
        [tools.require("pg_restore"), "--exit-on-error", "-f", os.devnull, str(dump)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        tail = (proc.stderr.strip().splitlines() or ["no output"])[-1]
        raise UpgradeError(f"The database backup could not be verified (pg_restore: {tail}). Nothing was changed.")


def check_vault_present() -> None:
    """Every vault file exists with its recorded size, before migrating; otherwise the post-migration check
    would fail only after the database had changed."""
    from caseorg_core.platform.management.commands.verify_vault import verify as verify_vault

    if not Path(settings.VAULT_DIR).is_dir() or not _has_table("documents_blob"):
        return
    report = verify_vault(quick=True)
    if not report["passed"]:
        raise UpgradeError(
            f"Vault check failed before the upgrade ({report['counts']}). Restore the missing evidence files "
            "from a backup first. Nothing was changed."
        )


def pending_restore_point(root: Path | None = None) -> Path | None:
    """The restore point of an upgrade that was interrupted or failed, if any (newest first)."""
    root = root or restore_point_root()
    if not root.is_dir():
        return None
    pending = sorted(p for p in root.iterdir() if (p / PENDING).is_file() and (p / "manifest.json").is_file())
    return pending[-1] if pending else None


def _mark_pending(folder: Path, result: "Result") -> None:
    (folder / PENDING).write_text(json.dumps({"from_schema": result.from_schema, "to_version": result.to_version}),
                                  encoding="utf-8")


def _clear_pending(folder: Path | None) -> None:
    if folder:
        (folder / PENDING).unlink(missing_ok=True)


def prune_restore_points(root: Path, keep: int = KEEP_RESTORE_POINTS) -> None:
    points = sorted(p for p in root.iterdir() if p.is_dir() and (p / "manifest.json").exists())
    for old in points[:-keep]:
        if (old / PENDING).exists():
            continue  # the only copy of the data from before an unfinished upgrade
        shutil.rmtree(old, ignore_errors=True)


def run_migrate() -> str:
    out = StringIO()
    call_command("migrate", interactive=False, verbosity=1, stdout=out)
    return out.getvalue()


def run_createcachetable() -> None:
    call_command("createcachetable", verbosity=0)


def run_hardening() -> str:
    """Re-apply role grants + RLS when the deployment uses a separate runtime role.

    ``setup_db_hardening --check`` checks the *current* role, which here is the owner role, so it
    would always fail. Instead this checks what matters after a migrate: every sensitive table has
    RLS and its policy, and the runtime role exists without superuser/BYPASSRLS.
    """
    app_role = os.environ.get("POSTGRES_APP_USER")
    if not app_role:
        return "skipped (no POSTGRES_APP_USER: single-role setup)"
    from caseorg_core.platform.rls import apply_rls

    status = apply_rls(connection, app_role=app_role, app_password=os.environ.get("POSTGRES_APP_PASSWORD") or None)
    if not status["all_rls_enabled"]:
        raise UpgradeError(
            f"Database security check failed: RLS on {status['rls_enabled_count']}/{status['rls_total_count']} "
            "sensitive tables."
        )
    with connection.cursor() as cur:
        cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = %s", [app_role])
        row = cur.fetchone()
    if row is None or row[0] or row[1]:
        raise UpgradeError(f"Database security check failed: runtime role '{app_role}' is missing or privileged.")
    return f"role '{app_role}' and RLS on {status['rls_enabled_count']} sensitive tables"


def verify(manifest: dict | None, *, allow_row_decrease: bool) -> str:
    call_command("check", verbosity=0)
    notes = []
    if manifest:
        now = row_counts()
        lower = [
            f"{t} {before}→{now[t]}"
            for t, before in manifest["row_counts"].items()
            if t in now and now[t] < before and not t.startswith(VOLATILE_PREFIXES)
        ]
        if lower and not allow_row_decrease:
            raise UpgradeError("Records went missing during the upgrade: " + ", ".join(lower[:5]))
        if lower:
            notes.append("allowed row decreases: " + ", ".join(lower[:5]))
    from caseorg_core.platform.management.commands.verify_vault import verify as verify_vault

    if Path(settings.VAULT_DIR).is_dir():
        report = verify_vault(quick=True)
        if not report["passed"]:
            raise UpgradeError(f"Vault check failed: {report['counts']}")
        notes.append(f"vault: {report['checked']} file(s) present")
    return "; ".join(notes) or "ok"


def restore(folder: Path) -> None:
    """Put the database back exactly as it was at the restore point."""
    name = db_params()["dbname"]
    if os.environ.get("PYTEST_CURRENT_TEST") and not name.startswith("test_"):
        raise RuntimeError(f"Refusing to restore over non-test database {name!r} during tests")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    schema = manifest["public_schema"]
    try:  # never drop the schema for a dump that cannot be restored
        verify_dump(folder / "db.dump", manifest.get("db_dump_sha256"))
        check_restore_tool(connection.pg_version)
    except UpgradeError as exc:
        raise RuntimeError(f"The restore point is not usable, the database was left as it is: {exc}") from exc
    connection.close()
    with _raw_connect() as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(schema["owner"])))
        if not schema["acl_is_null"]:
            conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
            for grantee, priv in schema["grants"]:
                target = sql.SQL("PUBLIC") if grantee == "PUBLIC" else sql.Identifier(grantee)
                conn.execute(sql.SQL("GRANT {} ON SCHEMA public TO {}").format(sql.SQL(priv), target))
    proc = processes.run(
        [tools.require("pg_restore"), "--exit-on-error", "--single-transaction", "--no-password", *_pg_args(),
         "-d", name,
         str(folder / "db.dump")],
        capture_output=True,
        text=True,
        env=_pg_env(),
    )
    if proc.returncode != 0:
        tail = (proc.stderr.strip().splitlines() or ["no output"])[-1]
        raise RuntimeError(f"pg_restore failed: {tail}")
    after = row_counts()
    diff = [t for t, n in manifest["row_counts"].items() if after.get(t) != n]
    if diff:
        raise RuntimeError("Restored row counts differ from the restore point: " + ", ".join(diff[:5]))


# --------------------------------------------------------------------------- orchestration


def _record(result: Result, started) -> None:
    try:
        if not _has_table("core_appupgrade"):
            return
        from caseorg_core.platform.models import AppUpgrade

        AppUpgrade.objects.create(
            from_version=result.from_version,
            to_version=result.to_version,
            from_schema=result.from_schema,
            to_schema=result.to_schema,
            started_at=started,
            finished_at=timezone.now(),
            status=result.status,
            steps=result.steps,
            restore_point=result.restore_point,
            detail=result.message,
        )
        from caseorg_core import audit
        from caseorg_core.audit import actions

        audit.record(None, actions.UPGRADE, target=("app", "", result.to_version or ""), actor_label="system",
                     detail={"from_version": result.from_version, "to_version": result.to_version,
                             "status": result.status, "from_schema": result.from_schema,
                             "to_schema": result.to_schema, "restored": result.status == "restored"})
    except Exception:  # noqa: BLE001 - recording must never turn success into failure
        pass


def _step(result: Result, name: str, fn, *args, **kwargs):
    t0 = time.monotonic()
    try:
        detail = fn(*args, **kwargs)
    except Exception as exc:
        result.steps.append({"step": name, "ok": False, "seconds": round(time.monotonic() - t0, 2),
                             "detail": str(exc)[:500]})
        raise
    result.steps.append({"step": name, "ok": True, "seconds": round(time.monotonic() - t0, 2),
                         "detail": (detail if isinstance(detail, str) else "")[:500]})
    return detail


def check_only() -> Result:
    state = version.schema_state()
    if state["status"] == version.NEWER_DATABASE:
        code, message = NEWER_DATABASE, _newer_message(state)
    elif state["status"] == version.NEEDS_UPGRADE:
        code, message = NEEDS_UPGRADE, f"Database needs an upgrade: {len(state['unapplied'])} change(s) to apply."
    elif pending_restore_point() is not None:
        code, message = NEEDS_UPGRADE, "An earlier upgrade did not finish; run the upgrade again to complete it."
    else:
        code, message = OK, f"Database is up to date ({state['fingerprint']})."
    return Result(code=code, status=state["status"], message=message, from_schema=state["fingerprint"])


def _newer_message(state: dict) -> str:
    return (
        "This database was used by a newer version of Case Organizer "
        f"({len(state['unknown'])} unknown change(s), e.g. {state['unknown'][0]}). "
        f"Install the latest version instead of {version.APP_VERSION}. Nothing was changed."
    )


def run_upgrade(*, restore_point: bool = True, allow_row_decrease: bool = False) -> Result:
    started = timezone.now()
    with _raw_connect() as lock_conn:
        lock_conn.execute("SET lock_timeout = '10min'")
        lock_conn.execute("SELECT pg_advisory_lock(%s)", [LOCK_KEY])
        try:
            return _run_locked(started, restore_point=restore_point, allow_row_decrease=allow_row_decrease)
        finally:
            lock_conn.execute("SELECT pg_advisory_unlock(%s)", [LOCK_KEY])


def _run_locked(started, *, restore_point: bool, allow_row_decrease: bool) -> Result:
    state = version.schema_state()
    prev = last_version()
    result = Result(code=OK, status="ok", message="", from_version=prev, from_schema=state["fingerprint"])

    if state["status"] == version.NEWER_DATABASE:
        result.code, result.status, result.message = NEWER_DATABASE, "failed", _newer_message(state)
        return result

    pending = pending_restore_point()
    if pending is not None and _manifest(pending).get("schema_fingerprint") == state["fingerprint"]:
        # No migration was recorded since that restore point (e.g. killed inside the first, atomic one, which
        # PostgreSQL rolled back). The older version may have been used since, so take a fresh restore point.
        _clear_pending(pending)
        pending = None
    if state["status"] == version.UP_TO_DATE and pending is None:
        run_createcachetable()
        result.to_schema = state["fingerprint"]
        result.status = "skipped"
        result.message = f"Database is up to date ({state['fingerprint']})."
        if prev != version.APP_VERSION:
            _record(result, started)
        return result

    folder = None
    if pending is not None:
        # An earlier run was killed or failed after the restore point. Keep that restore point: a new one
        # would capture the half-migrated database. Migrate resumes where it stopped.
        try:
            folder = _step(result, "resume", _check_pending, pending)
        except Exception as exc:  # noqa: BLE001
            result.code, result.status = UPGRADE_FAILED, "failed"
            result.restore_point = str(pending)
            result.message = (
                f"An earlier upgrade did not finish and its restore point cannot be used ({exc}). Keep the app "
                "stopped and preserve the database, logs and restore points for review."
            )
            _write_result(pending, result)
            return result
        result.restore_point = result.steps[-1]["detail"] = str(folder)
        result.from_version = _manifest(folder).get("from_version", prev)
    else:
        with connection.cursor() as cur:
            empty = not table_names(cur)
        if restore_point and not empty:
            try:
                folder = _step(result, "restore_point", make_restore_point, prev, state)
                result.restore_point = str(folder)
                result.steps[-1]["detail"] = str(folder)
                _step(result, "disk_space", check_disk_space, restore_point_root())
            except Exception as exc:  # noqa: BLE001
                result.code, result.status = NOT_CHANGED, "failed"
                result.message = (
                    str(exc) if isinstance(exc, UpgradeError) else f"Could not create the restore point: {exc}"
                )
                if folder:
                    _write_result(folder, result)
                return result
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8")) if folder else None
        if folder:
            _mark_pending(folder, result)
        _step(result, "migrate", run_migrate)
        _step(result, "createcachetable", run_createcachetable)
        _step(result, "hardening", run_hardening)
        _step(result, "verify", verify, manifest, allow_row_decrease=allow_row_decrease)
        result.to_schema = version.schema_state()["fingerprint"]
    except Exception as exc:  # noqa: BLE001
        reason = str(exc) if isinstance(exc, UpgradeError) else f"{type(exc).__name__}: {exc}"
        # The schema may be partially migrated. Even logging to AppUpgrade would
        # write to that database. Keep the result with the backup instead.
        if folder is None or getattr(settings, "UPGRADE_RESTORE_ON_FAILURE", False) is not True:
            result.code, result.status = UPGRADE_FAILED, "failed"
            result.message = "Database upgrade failed. Keep the app stopped and preserve the logs and backups for review."
            if folder:
                _write_result(folder, result)
            return result
        return _restore_after_failure(result, folder, started, reason)

    _clear_pending(folder)
    result.message = f"Upgraded the database to {version.APP_VERSION} ({result.to_schema})."
    if folder:
        _write_result(folder, result)
    _record(result, started)
    return result


def _manifest(folder: Path) -> dict:
    return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def _check_pending(folder: Path) -> Path:
    verify_dump(folder / "db.dump", _manifest(folder).get("db_dump_sha256"))
    check_disk_space(restore_point_root())
    return folder


def _restore_after_failure(result: Result, folder: Path, started, reason: str) -> Result:
    prev = result.from_version
    try:
        _step(result, "restore", restore, folder)
    except Exception as rexc:  # noqa: BLE001
        result.code, result.status = RESTORE_FAILED, "failed"
        result.message = (
            f"The upgrade failed ({reason}) and the automatic restore also failed ({rexc}). "
            f"Your data is safe in the restore point at {folder}; restore it before using the app."
        )
        _write_result(folder, result)
        return result
    _clear_pending(folder)
    result.code, result.status = RESTORED, "restored"
    result.message = (
        f"The update couldn't upgrade your data ({reason}). Nothing was lost: the database was restored "
        f"to how it was before. Keep using version {prev or 'the previous version'} and report this problem."
    )
    result.to_schema = _manifest(folder)["schema_fingerprint"]
    _write_result(folder, result)
    _record(result, started)
    return result


def restore_pending() -> Result:
    """Operator recovery: put the database back to the restore point of an unfinished upgrade."""
    started = timezone.now()
    with _raw_connect() as lock_conn:
        lock_conn.execute("SET lock_timeout = '10min'")
        lock_conn.execute("SELECT pg_advisory_lock(%s)", [LOCK_KEY])
        try:
            folder = pending_restore_point()
            state = version.schema_state()
            result = Result(code=OK, status="ok", message="", from_version=last_version(),
                            from_schema=state["fingerprint"])
            if folder is None:
                result.code, result.status = NOT_CHANGED, "failed"
                result.message = "No unfinished upgrade to restore. Nothing was changed."
                return result
            result.restore_point = str(folder)
            result.from_version = _manifest(folder).get("from_version", "")
            result = _restore_after_failure(result, folder, started, "restore requested")
            if result.code == RESTORED:
                result.message = (
                    "Restored the database to how it was before the unfinished upgrade. Nothing was lost. "
                    f"Keep using version {result.from_version or 'the previous version'} and report this problem."
                )
            return result
        finally:
            lock_conn.execute("SELECT pg_advisory_unlock(%s)", [LOCK_KEY])


def _write_result(folder: Path, result: Result) -> None:
    try:
        (folder / "result.json").write_text(json.dumps(result.as_dict(), indent=2), encoding="utf-8")
    except OSError:
        pass
