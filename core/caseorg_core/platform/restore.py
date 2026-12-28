"""Safe verification and restoration of backups created by ``backups.create_backup()`` or ``scripts/backup.sh``."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.db import connection
from psycopg import sql

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.platform import backup_check, processes, rls, tools, upgrade
from caseorg_core.platform.backups import BackupError

REQUIRED_FILES = ("manifest.json", "db.dump", "vault.tar")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_member(member: tarfile.TarInfo, resolved_root: Path) -> tarfile.TarInfo:
    """Refuse an archive entry that is a link or a special file, or that would land outside ``resolved_root``."""
    raw_name = member.name
    if not raw_name or raw_name.startswith(("/", "\\")):
        raise BackupError(f"Unsafe archive entry (absolute path): {raw_name!r}")
    if member.issym() or member.islnk() or member.isdev() or member.isfifo():
        raise BackupError(f"Unsafe archive entry (link or special file): {raw_name!r}")
    posix = PurePosixPath(raw_name)
    if posix.is_absolute() or ".." in posix.parts:
        raise BackupError(f"Unsafe archive entry (path traversal): {raw_name!r}")
    target = (resolved_root / raw_name).resolve()
    if target != resolved_root and resolved_root not in target.parents:
        raise BackupError(f"Unsafe archive entry (escapes target directory): {raw_name!r}")
    return member


def validate_tar_members(tf: tarfile.TarFile, dest_root: Path) -> list[tarfile.TarInfo]:
    """Validate every member of a tar archive against path traversal and unsafe file types."""
    resolved_root = dest_root.resolve()
    return [safe_member(member, resolved_root) for member in tf.getmembers()]


def _extract_tar_safely(tar_path: Path, dest_root: Path, *, mode: str = "r:*") -> int:
    """Validate all members first, then extract regular files and directories into ``dest_root``."""
    dest_root.mkdir(parents=True, exist_ok=True)
    file_count = 0
    with tarfile.open(tar_path, mode) as tf:
        members = validate_tar_members(tf, dest_root)
        for member in members:
            target = (dest_root / member.name).resolve()
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    continue
                if target.exists():
                    os.chmod(target, 0o600)
                with src, target.open("wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                if member.mode:
                    os.chmod(target, stat.S_IMODE(member.mode))
                file_count += 1
    return file_count


def _parse_and_verify_manifest(backup_dir: Path) -> tuple[dict, int]:
    """Verify ``manifest.json``, SHA-256 checksums of ``db.dump`` and ``vault.tar``, and ``vault.tar`` safety."""
    for name in REQUIRED_FILES:
        if not (backup_dir / name).is_file():
            raise BackupError(f"Backup is incomplete: missing {name}.")

    try:
        manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackupError(f"Invalid manifest.json: {exc}") from exc

    if not isinstance(manifest, dict):
        raise BackupError("Invalid manifest.json: expected a JSON object.")

    fmt = manifest.get("format")
    if fmt is not None and not str(fmt).startswith("case-organizer-backup/"):
        raise BackupError(f"Unsupported backup manifest format: {fmt!r}.")

    files_meta = manifest.get("files")
    if not isinstance(files_meta, dict):
        raise BackupError("Invalid manifest.json: missing 'files' section.")

    for fname in ("db.dump", "vault.tar"):
        entry = files_meta.get(fname)
        if not isinstance(entry, dict) or not entry.get("sha256"):
            raise BackupError(f"Invalid manifest.json: missing sha256 checksum for {fname}.")
        expected = str(entry["sha256"]).lower().strip()
        actual = _sha256_file(backup_dir / fname)
        if actual != expected:
            raise BackupError(
                f"Checksum mismatch for {fname}: expected {expected}, got {actual}."
            )

    vault_tar = backup_dir / "vault.tar"
    try:
        with tarfile.open(vault_tar, "r:*") as tf:
            members = validate_tar_members(tf, Path(settings.VAULT_DIR))
            vault_files = sum(1 for m in members if m.isfile())
    except tarfile.TarError as exc:
        raise BackupError(f"Invalid vault.tar archive: {exc}") from exc

    return manifest, vault_files


def _vault_blob_dirs(vault_dir: Path) -> list[Path]:
    dirs = []
    for candidate in (vault_dir / "blobs", vault_dir / "inbox" / "blobs"):
        if candidate.is_dir():
            dirs.append(candidate)
    cases_dir = vault_dir / "cases"
    if cases_dir.is_dir():
        for case_dir in sorted(cases_dir.iterdir()):
            if case_dir.is_dir() and (case_dir / "blobs").is_dir():
                dirs.append(case_dir / "blobs")
    return dirs


def _target_state() -> tuple[int, int]:
    """Return ``(public_table_count, vault_blob_file_count)`` for the current target."""
    with connection.cursor() as cur:
        tables = len(upgrade.table_names(cur))
    vault_files = sum(
        1 for d in _vault_blob_dirs(Path(settings.VAULT_DIR)) for p in d.rglob("*") if p.is_file()
    )
    return tables, vault_files


def _clear_tree(target: Path) -> None:
    if not target.is_dir():
        return
    for root, dirs, files in os.walk(target, topdown=False):
        root_path = Path(root)
        for name in files:
            p = root_path / name
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass
            p.unlink(missing_ok=True)
        for name in dirs:
            d = root_path / name
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass
            shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(target, ignore_errors=True)


def _clear_vault_blobs(vault_dir: Path) -> None:
    for sub in ("blobs", "inbox", "cases"):
        _clear_tree(vault_dir / sub)


def _restore_database(db_dump: Path, *, wipe_schema: bool) -> None:
    dbname = upgrade.db_params()["dbname"]
    if os.environ.get("PYTEST_CURRENT_TEST") and not dbname.startswith("test_"):
        raise RuntimeError(f"Refusing to restore over non-test database {dbname!r} during tests")

    try:
        pg_restore = tools.require("pg_restore")
    except tools.ToolMissing as exc:
        raise BackupError(f"Cannot restore the database: {exc}") from exc

    schema_acl = upgrade._schema_acl() if wipe_schema else None
    connection.close()

    if wipe_schema and schema_acl is not None:
        with upgrade._raw_connect() as conn:
            conn.execute("DROP SCHEMA public CASCADE")
            conn.execute("CREATE SCHEMA public")
            conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(schema_acl["owner"])))
            if not schema_acl["acl_is_null"]:
                conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
                for grantee, priv in schema_acl["grants"]:
                    target = sql.SQL("PUBLIC") if grantee == "PUBLIC" else sql.Identifier(grantee)
                    conn.execute(sql.SQL("GRANT {} ON SCHEMA public TO {}").format(sql.SQL(priv), target))

    cmd = [
        pg_restore,
        "--no-owner",
        "--no-privileges",
        "--exit-on-error",
        "--single-transaction",
        "--no-password",
        *upgrade._pg_args(),
        "-d",
        dbname,
        str(db_dump),
    ]
    proc = processes.run(
        cmd,
        env=upgrade._pg_env(),
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["unknown error"]
        raise BackupError(f"pg_restore failed: {tail[0]}")


def _verify_row_counts(manifest: dict) -> dict[str, int]:
    """Compare the restored database with the counts in the manifest. The background worker's own tables are left out:
    it may already be at work in the restored copy."""
    expected = {t: n for t, n in backup_check.expected_counts(manifest).items()
                if not t.startswith(upgrade.VOLATILE_PREFIXES)}
    if not expected:
        return {}
    with rls.rls_context(bypass=True):
        actual = upgrade.row_counts()
    mismatches = [f"{table}: expected {count}, got {actual.get(table)}"
                  for table, count in expected.items() if actual.get(table) != count]
    if mismatches:
        raise BackupError("Restored row counts differ from manifest: " + ", ".join(mismatches[:5]))
    return {k: actual[k] for k in expected}


def restore_backup(
    source: Path | str,
    *,
    yes: bool = False,
    force: bool = False,
    user=None,
) -> dict:
    """Verify and optionally restore a backup `.tar.gz` archive or backup directory."""
    src = Path(source)
    if not src.exists():
        raise BackupError(f"Backup source does not exist: {src}")

    with tempfile.TemporaryDirectory(prefix="cortex-restore-") as td:
        if src.is_dir():
            work_dir = src
            source_kind = "directory"
        elif src.is_file():
            work_dir = Path(td)
            source_kind = "archive"
            try:
                _extract_tar_safely(src, work_dir, mode="r:*")
            except tarfile.TarError as exc:
                raise BackupError(f"Invalid backup archive ({src.name}): {exc}") from exc
        else:
            raise BackupError(f"Backup source must be a .tar.gz file or directory: {src}")

        manifest, vault_files = _parse_and_verify_manifest(work_dir)
        # Read the database part to the end before anything here is replaced.
        try:
            facts = backup_check.dump_facts(work_dir / "db.dump")
        except tools.ToolMissing as exc:
            raise BackupError(f"Cannot restore the database: {exc}") from exc
        except backup_check.NotGood as exc:
            raise BackupError(str(exc)) from exc
        if backup_check.newer_than_this_app(manifest, facts):
            raise BackupError(backup_check.NEWER)
        tables, existing_vault_files = _target_state()

        summary = {
            "verified": True,
            "restored": False,
            "source": str(src),
            "source_kind": source_kind,
            "created_at": manifest.get("created_at"),
            "version": manifest.get("version"),
            "vault_files": vault_files,
            "records": sum(facts["counts"].values()),
            "target_tables": tables,
            "target_vault_files": existing_vault_files,
        }

        if not yes:
            return summary

        target_non_empty = tables > 0 or existing_vault_files > 0
        if target_non_empty and not force:
            raise BackupError(
                f"Target is not empty ({tables} database table(s), {existing_vault_files} vault file(s)). "
                "Re-run with --force to replace it."
            )

        _restore_database(work_dir / "db.dump", wipe_schema=target_non_empty and force)

        from caseorg_core.sync import restored

        restored.mark_restored()  # desktops syncing with this copy must notice that it went back in time

        vault_dir = Path(settings.VAULT_DIR)
        if target_non_empty and force:
            _clear_vault_blobs(vault_dir)
        extracted_vault_files = _extract_tar_safely(work_dir / "vault.tar", vault_dir, mode="r:*")
        tmp_dir = vault_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(tmp_dir, 0o700)
        except OSError:
            pass

        verified_counts = _verify_row_counts(manifest)

        audit.record(
            user,
            actions.BACKUP_RESTORED,
            target=("backup", 0, src.name),
            detail={
                "source_kind": source_kind,
                "forced": force,
                "vault_files": extracted_vault_files,
            },
        )

        summary["restored"] = True
        summary["extracted_vault_files"] = extracted_vault_files
        summary["verified_counts"] = verified_counts
        return summary
