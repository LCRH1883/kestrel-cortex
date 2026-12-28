"""Is a saved backup good? Reads the whole archive and changes nothing: not the backup, the database or the vault.

- ``dump_facts`` reads a database dump from start to end with ``pg_restore`` and counts the records in it. The counts are
  taken from the dump itself, so they are right even when people were working while the backup was made.
- ``check_archive`` reads a backup made by the app (``.tar.gz``): the fingerprint of the archive and of each part, unsafe
  paths, every evidence file against its own fingerprint, the database part, and whether this app is new enough for it.
- ``newer_than_this_app`` is also asked before any restore: an older app cannot use a newer database.

It does not put the database into a test copy; that needs the right to create databases and comes with the restore window.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import zlib
from collections import Counter
from pathlib import Path

from . import processes, tools, version

CHUNK = 1024 * 1024
MANIFEST_MOST = 5_000_000
SPARE_BYTES = 200_000_000  # left free on the temporary disk
SHA256 = re.compile(r"[0-9a-f]{64}")
COPY = re.compile(rb'COPY (?:"?public"?\.)?"?([A-Za-z0-9_]+)"? \((.*)\) FROM stdin;')
KEPT = {"django_migrations": ("app", "name"), "documents_blob": ("relative_path", "volume_id")}

DAMAGED = "This backup is damaged. Nothing was changed."
NEWER = "This backup was made by a newer version of the app. Update the app before using it. Nothing was changed."


class NotGood(Exception):
    """Why a backup cannot be used: ``code`` for the screen, the message in plain words, ``part`` what it is about."""

    def __init__(self, code: str, message: str, part: str = ""):
        super().__init__(message)
        self.code, self.part = code, part


# --------------------------------------------------------------------------- the database part


def dump_facts(db_dump: Path) -> dict:
    """{"counts": {table: records}, "django_migrations": [(app, name)], "documents_blob": [(path, drive or None)]}."""
    counts: dict[str, int] = {}
    kept: dict[str, list[tuple]] = {name: [] for name in KEPT}
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
            [tools.require("pg_restore"), "--data-only", "--file=-", str(db_dump)],
            stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL, **processes.own_group()) as proc:
        try:
            table, picked = None, None
            for line in proc.stdout:
                if table is None:
                    if line.startswith(b"COPY ") and (found := COPY.match(line)):
                        table = found[1].decode()
                        counts[table] = 0
                        names = [c.strip().strip(b'"').decode() for c in found[2].split(b",")]
                        picked = [names.index(c) for c in KEPT[table]] if set(KEPT.get(table, "?")) <= set(names) else None
                elif line.rstrip(b"\r\n") == b"\\.":
                    table = None
                else:
                    counts[table] += 1
                    if picked is not None:
                        values = line.rstrip(b"\r\n").decode().split("\t")
                        kept[table].append(tuple(None if values[i] == "\\N" else values[i] for i in picked))
        except BaseException:
            processes.end_group(proc)
            raise
    if proc.returncode != 0 or table is not None or not counts:
        raise NotGood("damaged", DAMAGED, "database")
    return {"counts": counts, **kept}


def _number(text) -> tuple[int, ...] | None:
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(map(int, found.groups())) if found else None


def newer_than_this_app(manifest: dict, facts: dict) -> bool:
    """The backup's app version is higher, or its database holds a change this app does not know."""
    from django.db.migrations.loader import MigrationLoader

    made_by, this = _number(manifest.get("version")), _number(version.APP_VERSION)
    if made_by and this and made_by > this:
        return True
    known = set(MigrationLoader(None, ignore_no_migrations=True).disk_migrations)
    return any(key not in known for key in facts["django_migrations"])


def expected_counts(manifest: dict) -> dict[str, int]:
    """The record counts a backup's manifest names (older app backups name none; -1 marks a table that did not exist)."""
    saved = manifest.get("counts") or manifest.get("row_counts")
    return {t: n for t, n in saved.items() if type(n) is int and n >= 0} if isinstance(saved, dict) else {}


# --------------------------------------------------------------------------- the whole archive


class _Hashed:
    """A stream that is fingerprinted while it is read."""

    def __init__(self, raw):
        self.raw, self.digest = raw, hashlib.sha256()

    def read(self, size=-1):
        data = self.raw.read(size)
        self.digest.update(data)
        return data

    def finish(self) -> str:
        while self.read(CHUNK):
            pass
        return self.digest.hexdigest()


def _save(source: _Hashed, target: Path, size: int) -> str:
    if shutil.disk_usage(target.parent).free < size + SPARE_BYTES:
        raise NotGood("no_space", "There is not enough free space to check this backup. Nothing was changed.")
    with target.open("wb") as out:
        shutil.copyfileobj(source, out, CHUNK)
    return source.finish()


def _vault_part(source: _Hashed) -> tuple[str, set[str]]:
    """(fingerprint of vault.tar, the files in it). Each evidence file is named by its own fingerprint."""
    from .restore import safe_member

    found: set[str] = set()
    root = Path("/vault").resolve()
    with tarfile.open(fileobj=source, mode="r|") as inner:
        for member in inner:
            safe_member(member, root)
            if not member.isfile():
                continue
            digest, name = hashlib.sha256(), member.name.rsplit("/", 1)[-1]
            data = inner.extractfile(member)
            while chunk := data.read(CHUNK):
                digest.update(chunk)
            if SHA256.fullmatch(name) and digest.hexdigest() != name:
                raise NotGood("damaged", DAMAGED, "files")
            found.add(member.name)
    return source.finish(), found


def _read(path: Path, sha256: str, work: Path) -> tuple[dict, dict[str, str], set[str]]:
    from .restore import safe_member

    prints: dict[str, str] = {}
    files: set[str] = set()
    manifest = None
    with path.open("rb") as raw:
        whole = _Hashed(raw)
        with tarfile.open(fileobj=whole, mode="r|gz") as outer:
            for member in outer:
                safe_member(member, work)
                if not member.isfile():
                    continue
                part = _Hashed(outer.extractfile(member))
                if member.name == "db.dump":
                    prints["db.dump"] = _save(part, work / "db.dump", member.size)
                elif member.name == "vault.tar":
                    prints["vault.tar"], files = _vault_part(part)
                elif member.name == "manifest.json" and member.size <= MANIFEST_MOST:
                    manifest = json.loads(part.read())
        if sha256 and whole.finish() != sha256:
            raise NotGood("damaged", DAMAGED, "archive")
    if not isinstance(manifest, dict) or set(prints) != {"db.dump", "vault.tar"}:
        raise NotGood("damaged", DAMAGED, "incomplete")
    return manifest, prints, files


def _saved_print(manifest: dict, name: str) -> str | None:
    parts = manifest.get("files")
    entry = parts.get(name) if isinstance(parts, dict) else None
    return entry.get("sha256") if isinstance(entry, dict) else None


def check_archive(path: Path, sha256: str = "") -> dict:
    """Read a whole backup archive. Raises ``NotGood`` with the reason, or returns what is in it."""
    from .backups import BackupError

    with tempfile.TemporaryDirectory(prefix="cortex-check-") as td:
        work = Path(td).resolve()  # a Mac reaches its temporary folder through a link
        try:
            manifest, prints, files = _read(path, sha256, work)
        except (tarfile.TarError, EOFError, zlib.error, ValueError, BackupError) as exc:
            raise NotGood("damaged", DAMAGED, "archive") from exc
        except OSError as exc:
            raise NotGood("unreadable", "The backup could not be read to the end. Check the disk it is on and try again. "
                          "Nothing was changed.") from exc
        for name, found in prints.items():
            if _saved_print(manifest, name) != found:
                raise NotGood("damaged", DAMAGED, "database" if name == "db.dump" else "files")
        facts = dump_facts(work / "db.dump")
    expected = expected_counts(manifest)
    if any(facts["counts"].get(table) != n for table, n in expected.items()):
        raise NotGood("damaged", DAMAGED, "counts")
    if newer_than_this_app(manifest, facts):
        raise NotGood("newer", NEWER)
    drives = Counter(drive is not None for name, drive in facts["documents_blob"] if name not in files)
    return {
        "made_at": manifest.get("created_at"),
        "version": manifest.get("version"),
        "records": sum(facts["counts"].values()),
        "files": len(files),
        "counts_compared": bool(expected),
        # Listed in the database but not in this backup: on a drive that was away, or missing when it was made.
        "files_away": drives[True],
        "files_missing": drives[False],
    }
