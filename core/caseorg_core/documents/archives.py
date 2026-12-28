"""ZIP upload (CF3): import every file in a .zip through the normal intake, keeping each file's folder.

Safety, checked for the whole archive before anything is imported:
- a member path that is absolute, has a drive letter or climbs out with ``..`` refuses the whole archive (zip-slip);
- limits on the number of files, the total expanded size and the size of each file (zip bombs);
- symbolic links, folders, hidden files and macOS resource forks are skipped, never followed.

Nothing is written to disk under a member's name: each member is streamed into the vault's own temp file, so a
crafted path can never reach the file system. A ZIP inside the ZIP is opened too (one level), its folder named after
it. The archive itself is not kept as an item; each member is, with ``EvidenceDetails.source_folder`` set to its
folder. Identical files are imported once: a repeat inside the archive, or a file the case already holds, is listed
as a duplicate of the existing item instead of becoming a second one.
"""

from __future__ import annotations

import hashlib
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from caseorg_core import audit
from caseorg_core.audit import actions

from . import vault
from .detect import UnsupportedFile, is_zip_archive
from .intake import MAIL_AREAS, DuplicateEvidence, ImportMeta, import_file
from .vault import UploadTooLarge

MAX_MEMBERS = 2000
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_MEMBER_BYTES = vault.MAX_UPLOAD_BYTES
MAX_RATIO = 200  # expanded size / compressed size of one member
MAX_DEPTH = 1  # a zip inside the zip is opened; one inside that is skipped
SKIPPED_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}


class ArchiveRefused(UnsupportedFile):
    """The archive is unsafe or too large; nothing in it was imported."""


@dataclass
class ArchiveResult:
    imported: list[dict] = field(default_factory=list)  # {path, label, replayed}
    duplicates: list[dict] = field(default_factory=list)  # {path, labels}
    skipped: list[dict] = field(default_factory=list)  # {path, reason}
    folders: list[str] = field(default_factory=list)

    def as_json(self) -> dict:
        return {"imported": self.imported, "duplicates": self.duplicates, "skipped": self.skipped,
                "folders": self.folders}


def member_path(name: str) -> PurePosixPath:
    """The member's path inside the archive, or ArchiveRefused when it would leave the archive's folder."""
    clean = name.replace("\\", "/")
    if "\x00" in clean or clean.startswith("/") or (len(clean) > 1 and clean[1] == ":"):
        raise ArchiveRefused(f"The archive has an unsafe file path ({name[:80]}). Nothing was imported.")
    path = PurePosixPath(clean)
    if any(part == ".." for part in path.parts):
        raise ArchiveRefused(f"The archive has an unsafe file path ({name[:80]}). Nothing was imported.")
    return path


def _skip_reason(info: zipfile.ZipInfo, path: PurePosixPath) -> str:
    if info.is_dir():
        return "folder"
    mode = info.external_attr >> 16
    if mode and stat.S_ISLNK(mode):
        return "A link, not a file"
    if any(part.startswith(".") or part == "__MACOSX" for part in path.parts) or path.name.lower() in SKIPPED_NAMES:
        return "hidden"
    return ""


@dataclass
class _Budget:
    members: int = 0
    total: int = 0


def _members(zf: zipfile.ZipFile, budget: _Budget) -> list[tuple[zipfile.ZipInfo, PurePosixPath, str]]:
    """Check the whole archive first; returns (info, path, skip reason) for every entry."""
    out = []
    for info in zf.infolist():
        path = member_path(info.filename)
        reason = _skip_reason(info, path)
        out.append((info, path, reason))
        if reason:
            continue
        budget.members += 1
        budget.total += info.file_size
        if budget.members > MAX_MEMBERS:
            raise ArchiveRefused(f"The archive has more than {MAX_MEMBERS} files. Split it and try again.")
        if budget.total > MAX_TOTAL_BYTES:
            raise ArchiveRefused("The archive expands to more than 2 GB. Split it and try again.")
        if info.file_size > MAX_MEMBER_BYTES:
            raise ArchiveRefused(f"{path} is larger than {MAX_MEMBER_BYTES // (1024 * 1024)} MB.")
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO and info.file_size > 1024 * 1024:
            raise ArchiveRefused(f"{path} expands unreasonably; the archive may be damaged or a zip bomb.")
    return out


def _sha256(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> str:
    digest = hashlib.sha256()
    with zf.open(info) as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _request_id(request_id: str, path: str) -> str:
    return f"{request_id[:40]}-z{hashlib.sha1(path.encode()).hexdigest()[:20]}"  # noqa: S324 - an id, not security


def import_archive(*, user, stream, filename: str, proceeding, request_id: str, meta: ImportMeta | None = None,
                   synthetic: bool = False, batch=None) -> ArchiveResult:
    """Import every file in the uploaded .zip ``stream``. Raises ArchiveRefused (nothing imported) when unsafe."""
    temp = vault.receive(stream)
    try:
        if not is_zip_archive(temp.path, filename):
            raise UnsupportedFile("This file has a .zip name but is not a ZIP archive.")
        result = ArchiveResult()
        root = PurePosixPath(filename.replace("\\", "/")).name
        with zipfile.ZipFile(temp.path) as zf:
            budget = _Budget()
            plan = _members(zf, budget)  # refuses the whole archive before any import
            _import_members(zf, plan, root, 0, budget, result, seen={}, user=user, proceeding=proceeding,
                            request_id=request_id, meta=meta, synthetic=synthetic, batch=batch)
    except zipfile.BadZipFile as exc:
        raise UnsupportedFile("The ZIP archive is damaged.") from exc
    finally:
        temp.discard()
    result.folders = sorted({row["folder"] for row in result.imported if row.get("folder")})
    audit.record(user, actions.EVIDENCE_ARCHIVE_IMPORTED, proceeding=proceeding,
                 detail={"filename": filename[:255], "imported": len(result.imported),
                         "duplicates": len(result.duplicates), "skipped": len(result.skipped)})
    return result


def _import_members(zf, plan, folder: str, depth: int, budget: _Budget, result: ArchiveResult, *, seen: dict,
                    user, proceeding, request_id, meta, synthetic, batch=None) -> None:
    from . import details

    for info, path, reason in plan:
        where = f"{folder}/{path}"
        if reason in ("folder", "hidden"):
            continue
        if reason:
            result.skipped.append({"path": where, "reason": reason})
            continue
        if path.suffix.lower() == ".zip":
            if depth >= MAX_DEPTH:
                result.skipped.append({"path": where, "reason": "A ZIP inside a ZIP inside a ZIP is not opened"})
                continue
            inner = vault.receive(zf.open(info), MAX_MEMBER_BYTES)
            try:
                if zipfile.is_zipfile(inner.path):
                    with zipfile.ZipFile(inner.path) as nested:
                        _import_members(nested, _members(nested, budget), where, depth + 1, budget, result,
                                        seen=seen, user=user, proceeding=proceeding, request_id=request_id,
                                        meta=meta, synthetic=synthetic, batch=batch)
                    continue
            finally:
                inner.discard()
        sha = _sha256(zf, info)
        if sha in seen:
            result.duplicates.append({"path": where, "labels": [seen[sha]]})
            continue
        member_folder = str(PurePosixPath(where).parent)
        try:
            with zf.open(info) as member:
                imported = import_file(
                    user=user, stream=member, filename=path.name, proceeding=proceeding,
                    request_id=_request_id(request_id, where), meta=meta, synthetic=synthetic,
                    check_duplicate=proceeding is not None, area_by_kind=MAIL_AREAS,
                    max_bytes=MAX_MEMBER_BYTES, batch=batch,
                )
        except DuplicateEvidence as exc:
            seen[sha] = exc.labels[0]
            result.duplicates.append({"path": where, "labels": exc.labels})
            continue
        except (UnsupportedFile, UploadTooLarge) as exc:
            result.skipped.append({"path": where, "reason": str(exc)})
            continue
        item = imported.acquisition.evidence_item
        seen[sha] = item.label
        if not imported.replayed:
            details.apply(item, {"source_folder": member_folder[:1000]}, user=user, proceeding=proceeding)
        result.imported.append({"path": where, "label": item.label, "title": item.title, "folder": member_folder,
                                "area": item.area, "replayed": imported.replayed})
