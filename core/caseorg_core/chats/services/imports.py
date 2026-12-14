"""Bringing chat exports in: browser upload, or a file or export folder on a configured import drive.

Originals go into the vault through the normal intake (documents.intake.import_file) as kind
``chat``; the ChatSource with the user's settings is created in the same transaction, so the
parse job (queued on commit) always sees them. An export folder (chat .txt plus its media) keeps
every file: the .txt becomes the chat source and each other file becomes its own evidence item
linked to it (documents.FamilyLink, role attachment), imported by a background job.
"""

from __future__ import annotations

import hashlib
import os
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django_q.tasks import async_task

from caseorg_core.documents import scope
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.intake import ImportMeta, ImportResult, import_file
from caseorg_core.documents.models import Acquisition, DocumentVersion, FamilyLink, UseGrant

from ..models import ChatSource
from . import purview_manifest
from .sources import ZIP_MAGIC

CHAT_SUFFIXES = {".txt", ".zip", ".html", ".htm"}
PATH_IMPORT_MAX_BYTES = 64 * 1024 * 1024 * 1024


class ImportPathError(Exception):
    pass


@dataclass
class ChatSettings:
    timezone: str = "UTC"
    timezone_confirmed: bool = False
    date_order: str = ""
    self_name: str = ""
    profile_key: str = ""
    title: str = ""


@dataclass
class ChatImport:
    result: ImportResult
    source: ChatSource | None  # None: a replayed request id that names something other than this chat import
    companions_queued: int = 0
    label_visible: bool = True
    skipped: list[str] = field(default_factory=list)


def media_type_for(path_or_name: str, head: bytes) -> str:
    if head.startswith(ZIP_MAGIC):
        return "application/zip"
    if str(path_or_name).lower().endswith((".html", ".htm")):
        return "text/html"
    return "text/plain"


def _source_defaults(result: ImportResult, chat: ChatSettings, user) -> dict:
    return {
        "title": chat.title or result.version.evidence_item.title,
        "timezone": chat.timezone or "UTC",
        "timezone_confirmed": chat.timezone_confirmed,
        "date_order": chat.date_order,
        "self_name": chat.self_name,
        "profile_key": chat.profile_key,
        "created_by": user,
    }


def import_stream(*, user, stream, filename: str, proceeding, request_id: str, meta: ImportMeta,
                  chat: ChatSettings, batch=None, max_bytes: int | None = None) -> ChatImport:
    head = stream.read(4)
    stream.seek(0)
    suffix = Path(filename).suffix.lower()
    if suffix not in CHAT_SUFFIXES and not head.startswith(ZIP_MAGIC):
        raise UnsupportedFile("Chat exports are .txt or .html files, or .zip exports")
    with transaction.atomic():
        result = import_file(
            user=user, stream=stream, filename=filename, proceeding=proceeding, request_id=request_id, meta=meta,
            batch=batch, kind=DocumentVersion.Kind.CHAT, media_type=media_type_for(filename, head),
            max_bytes=max_bytes,
        )
        if result.replayed:
            # request ids are global: a replay may name another file, proceeding or the Inbox.
            visible = _visible_here(result, proceeding)
            if not visible or result.version.kind != DocumentVersion.Kind.CHAT:
                return ChatImport(result=result, source=None, label_visible=visible)
        source, _ = ChatSource.objects.get_or_create(version=result.version,
                                                    defaults=_source_defaults(result, chat, user))
    return ChatImport(result=result, source=source)


def _visible_here(result: ImportResult, proceeding) -> bool:
    item = result.version.evidence_item
    if proceeding is None:
        return not result.acquisition.grants.exists()  # an Inbox import replayed into the Inbox
    return scope.visible_items(proceeding).filter(pk=item.pk).exists()


def open_regular(path: Path):
    """Open a regular file for reading without following a final symlink or blocking on a FIFO."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError) as exc:
        raise ImportPathError("That file can't be opened (links and special files are not imported)") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ImportPathError("Only ordinary files can be imported")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _is_regular(p: Path) -> bool:
    try:
        return stat.S_ISREG(p.lstat().st_mode)
    except OSError:
        return False


# ------------------------------------------------------------------ import drive (paths)


def import_roots() -> list[Path]:
    return [Path(p).resolve() for p in getattr(settings, "CHAT_IMPORT_DIRS", []) if p]


def resolve_import_path(raw: str) -> Path:
    """An existing path inside a configured import root, with symlinks resolved."""
    roots = import_roots()
    if not roots:
        raise ImportPathError("No import folder is configured on the server (CHAT_IMPORT_DIRS)")
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = roots[0] / candidate
    try:
        resolved = candidate.resolve()
        inside = any(resolved == r or r in resolved.parents for r in roots)
        exists = inside and resolved.exists()
    except (OSError, ValueError) as exc:  # NUL byte, symlink loop, unreadable parent
        raise ImportPathError("That path can't be used") from exc
    if not inside:
        raise ImportPathError("That path is outside the import folders")
    if not exists:
        raise ImportPathError("No such file or folder")
    return resolved


def find_chat_file(folder: Path) -> Path:
    """The chat text file of an export folder. Symlinks and special files are never chosen."""
    try:
        texts = sorted(p for p in folder.iterdir() if p.suffix.lower() == ".txt" and not p.name.startswith(".")
                       and _is_regular(p))
    except OSError as exc:
        raise ImportPathError("That folder can't be read") from exc
    if not texts:
        raise ImportPathError("No chat text file (.txt) in that folder")
    def rank(p: Path):
        return (p.name != "_chat.txt", not p.name.lower().startswith("whatsapp chat"), -p.lstat().st_size, p.name)
    return sorted(texts, key=rank)[0]


def import_path(*, user, raw_path: str, proceeding, request_id: str, meta: ImportMeta, chat: ChatSettings,
                batch=None) -> ChatImport:
    path = resolve_import_path(raw_path)
    folder = None
    if path.is_dir():
        folder = path
        path = find_chat_file(folder)
        if path.resolve().parent != folder:
            raise ImportPathError("That path is outside the import folders")
    with open_regular(path) as stream:
        out = import_stream(user=user, stream=stream, filename=path.name, proceeding=proceeding,
                            request_id=request_id, meta=meta, chat=chat, batch=batch,
                            max_bytes=PATH_IMPORT_MAX_BYTES)
    if folder is not None and out.source is not None:
        names = sorted(p.name for p in folder.iterdir()
                       if p != path and not p.name.startswith(".") and _is_regular(p))
        if names:
            queue_companions(out.result, str(folder), names)
            out.companions_queued = len(names)
        skipped = sorted(p.name + "/" for p in folder.iterdir() if p.is_dir())
        out.skipped = skipped
    return out


def queue_companions(result: ImportResult, folder: str, names: list[str]) -> None:
    acquisition_id = result.acquisition.id
    transaction.on_commit(lambda: async_task(
        "caseorg_core.chats.services.imports.import_companions", acquisition_id, folder, names,
        task_name=f"chat-companions-{acquisition_id}-{int(time.time())}",
    ))


def import_companions(acquisition_id: int, folder: str, names: list[str]) -> dict:
    """Background job: store each file next to the chat as its own item linked to the chat."""
    acquisition = Acquisition.objects.select_related("evidence_item", "created_by").get(id=acquisition_id)
    version = acquisition.evidence_item.versions.get(blob=acquisition.blob)
    grant = acquisition.grants.filter(status=UseGrant.Status.APPROVED).select_related("proceeding").first()
    proceeding = grant.proceeding if grant else None
    root = resolve_import_path(folder)
    counts = {"imported": 0, "existing": 0, "failed": 0}
    for name in names:
        digest = hashlib.sha256(name.encode()).hexdigest()
        locator = name if len(name) <= 200 else f"{name[:150]}#{digest[:40]}"
        if FamilyLink.objects.filter(parent_version=version, filename=name, locator__in=[locator, name[:200]]).exists():
            counts["existing"] += 1
            continue
        path = root / name
        if "/" in name or "\0" in name or name in ("", ".", "..") or not _is_regular(path):
            counts["failed"] += 1
            continue
        try:
            with open_regular(path) as stream, transaction.atomic():
                child = import_file(
                    user=acquisition.created_by, stream=stream, filename=name, proceeding=proceeding,
                    request_id=f"chatc-{acquisition.id}-{hashlib.sha256(name.encode()).hexdigest()[:24]}",
                    meta=ImportMeta(title=name, method=acquisition.method, received_from=acquisition.received_from,
                                    received_on=acquisition.received_on, conditions=acquisition.conditions),
                    synthetic=acquisition.evidence_item.is_synthetic, fallback_kind=DocumentVersion.Kind.OTHER,
                    max_bytes=PATH_IMPORT_MAX_BYTES,
                )
                occurrence = (FamilyLink.objects.filter(parent_version=version).aggregate(m=Max("occurrence"))["m"]
                              or 0) + 1
                FamilyLink.objects.create(
                    parent_version=version, child_item=child.acquisition.evidence_item, child_version=child.version,
                    child_acquisition=child.acquisition, role=FamilyLink.Role.ATTACHMENT, locator=locator,
                    filename=name[:255], occurrence=occurrence,
                )
            counts["imported"] += 1
        except Exception:  # noqa: BLE001 - one bad file must not stop the rest
            counts["failed"] += 1
    with transaction.atomic():
        source = ChatSource.objects.select_for_update().get(version=version)
        source.stats = {**(source.stats or {}), "companions": {**counts, "queued": len(names)}}
        source.save(update_fields=["stats"])
    if counts["imported"]:
        reparse(source)
    return counts


def reparse(source: ChatSource) -> int:
    """Queue a new parse generation with the source's current settings. Returns the run id."""
    from caseorg_core.extraction.jobs import queue_extraction

    with transaction.atomic():
        ChatSource.objects.filter(id=source.id).update(status=ChatSource.Status.PENDING)
        return queue_extraction(source.version).id


def list_dir(raw: str) -> dict:
    """Entries of a folder under an import root, for the path picker (names only)."""
    path = resolve_import_path(raw or "")
    if not path.is_dir():
        raise ImportPathError("Not a folder")
    roots = import_roots()
    entries = []
    try:
        children = list(path.iterdir())
    except OSError as exc:
        raise ImportPathError("That folder can't be read") from exc
    for p in children:
        if p.name.startswith("."):
            continue
        try:
            st = p.lstat()  # never follow a link out of the import folder for size or type
        except OSError:
            continue
        is_dir, is_file, is_link = stat.S_ISDIR(st.st_mode), stat.S_ISREG(st.st_mode), stat.S_ISLNK(st.st_mode)
        entries.append({"name": p.name, "dir": is_dir, "link": is_link,
                        "size": st.st_size if is_file else None,
                        "chat": is_file and p.suffix.lower() in CHAT_SUFFIXES,
                        # A whole Purview eDiscovery export: imported in one go by services/purview.py.
                        "purview": is_dir and purview_manifest.is_export(p)})
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    root = next(r for r in roots if path == r or r in path.parents)
    rel = os.path.relpath(path, root)
    return {"root": str(root), "path": str(path), "relative": "" if rel == "." else rel,
            "parent": None if path == root else str(path.parent), "entries": entries[:2000],
            "purview": purview_manifest.is_export(path)}
