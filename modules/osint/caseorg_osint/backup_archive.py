"""One portable file holding a database dump and every preserved original it refers to.

The dump is taken first. Originals are published before their receipts commit, and permanent deletion
waits while the vault is read, so the workspace can stay open. An original deleted between the dump and
the vault read is left out: after a restore it is back in the Trash, without its bytes.
"""

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import tempfile
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.loader import MigrationLoader

from caseorg_core.workspaces.vault import CHUNK, open_verified, publish, stage

from .documents.scope import original_path
from .models import Investigation
from .original_models import Acquisition
from .workspace_lock import reading_vault

FORMAT = 1
MANIFEST, DUMP = "manifest.json", "database.dump"
MANIFEST_LIMIT = 64 * 1024 * 1024
BLOB = re.compile(r"vault/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/([0-9a-f]{64})")
LABELS = ("osint", "workspaces")


class BackupError(Exception):
    pass


def summary(manifest):
    return (f"Investigations: {manifest['investigations']}\nPreserved files: {len(manifest['originals'])}\n"
            f"Created: {manifest['created_at']}")


def _applied():
    rows = MigrationLoader(connection).applied_migrations
    return sorted(f"{app}.{name}" for app, name in rows if app in LABELS)


def _known():
    return {f"{app}.{name}" for app, name in MigrationLoader(None).disk_migrations}


def originals():
    rows = Acquisition.objects.order_by("pk").values_list("investigation__matter_id", "sha256", "size")
    return sorted({(str(matter), sha256, size) for matter, sha256, size in rows})


def _add(archive, name, stream, size):
    entry = tarfile.TarInfo(name)
    entry.size = size
    entry.mode = 0o600
    archive.addfile(entry, stream)


def write(dump, out):
    """Copy `dump` and the vault to `out`. Return the originals that failed verification."""
    with tempfile.TemporaryFile() as held, reading_vault():
        digest = hashlib.sha256()
        while chunk := dump.read(CHUNK):
            digest.update(chunk)
            held.write(chunk)
        size = held.tell()
        held.seek(0)
        if held.read(5) != b"PGDMP":
            raise BackupError("The database copy is incomplete. No backup was made.")
        held.seek(0)
        included, missing = [], []
        for matter, sha256, length in originals():
            try:
                open_verified(original_path(matter, sha256), sha256, length).close()
                included.append([matter, sha256, length])
            except OSError:
                missing.append([matter, sha256, length])
        manifest = json.dumps({
            "format": FORMAT, "product": "osint", "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "migrations": _applied(), "investigations": Investigation.objects.count(),
            "database": {"sha256": digest.hexdigest(), "size": size}, "originals": included, "missing": missing,
        }).encode()
        with tarfile.open(fileobj=out, mode="w|") as archive:
            _add(archive, MANIFEST, io.BytesIO(manifest), len(manifest))
            _add(archive, DUMP, held, size)
            for matter, sha256, length in included:
                with open_verified(original_path(matter, sha256), sha256, length) as stream:
                    _add(archive, f"vault/{matter}/{sha256}", stream, length)
    return missing


def _manifest(archive):
    entry = archive.next()
    if entry is None or entry.name != MANIFEST or not entry.isreg() or entry.size > MANIFEST_LIMIT:
        raise BackupError("This is not a Kestrel Cortex OSINT backup.")
    try:
        manifest = json.loads(archive.extractfile(entry).read())
        product, version, migrations = manifest["product"], manifest["format"], set(manifest["migrations"])
        expected = {f"vault/{matter}/{sha256}": size for matter, sha256, size in manifest["originals"]}
        database = manifest["database"]["sha256"], manifest["database"]["size"]
    except (ValueError, KeyError, TypeError) as exc:
        raise BackupError("This backup is damaged or incomplete.") from exc
    if product != "osint":
        raise BackupError("This backup belongs to a different product.")
    if version != FORMAT or migrations - _known():
        raise BackupError("This backup was made by a newer version of OSINT. Update OSINT, then restore it.")
    return manifest, expected, database


def read(source, *, on_original=None, dump_to=None):
    """Read a whole backup and verify every byte. Pass each verified original to `on_original`."""
    try:
        with tarfile.open(fileobj=source, mode="r|") as archive:
            manifest, expected, database = _manifest(archive)
            seen_dump = False
            # Iterating the archive would return the manifest again.
            while (entry := archive.next()) is not None:
                if not entry.isreg():
                    raise BackupError("This backup contains an unexpected item.")
                stream = archive.extractfile(entry)
                if entry.name == DUMP and not seen_dump:
                    seen_dump = True
                    digest = hashlib.sha256()
                    while chunk := stream.read(CHUNK):
                        digest.update(chunk)
                        if dump_to is not None:
                            dump_to.write(chunk)
                    if (digest.hexdigest(), entry.size) != database:
                        raise BackupError("The database copy in this backup is damaged.")
                    continue
                match = BLOB.fullmatch(entry.name)
                if match is None or expected.pop(entry.name, None) != entry.size:
                    raise BackupError("This backup contains an unexpected item.")
                matter, sha256 = match.groups()
                if on_original is None:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
                        raise BackupError("A preserved file in this backup is damaged.")
                else:
                    on_original(matter, sha256, entry.size, stream)
            if not seen_dump or expected:
                raise BackupError("This backup is incomplete.")
            return manifest
    except (tarfile.TarError, EOFError) as exc:
        raise BackupError("This backup is damaged or incomplete.") from exc


def restore_original(matter, sha256, size, stream):
    """Add a verified original. Existing files stay, and a damaged copy is set aside, never deleted."""
    root = Path(settings.OSINT_VAULT_DIR)
    temp = stage(stream, root / matter / "tmp", size)
    try:
        if temp.sha256 != sha256 or temp.size != size:
            raise BackupError("A preserved file in this backup is damaged.")
        target = original_path(matter, sha256)
        try:
            open_verified(target, sha256, size).close()
        except FileNotFoundError:
            pass
        except OSError:
            target.rename(target.with_name(f"{sha256}.damaged-{uuid4().hex[:8]}"))
        publish(temp, target, vault_root=root)
    finally:
        temp.discard()


def in_use():
    return get_user_model().objects.exists()


def unverified():
    """Originals whose receipts exist but whose bytes are missing or damaged."""
    failed = []
    for matter, sha256, size in originals():
        try:
            open_verified(original_path(matter, sha256), sha256, size).close()
        except OSError:
            failed.append([matter, sha256, size])
    return failed
