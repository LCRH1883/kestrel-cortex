"""Import native messages from a read-only Maildir ZIP snapshot held in the vault."""

import hashlib
import stat
import zipfile
import zlib
from collections import Counter
from pathlib import PurePosixPath

from django.db import transaction

from caseorg_core.documents import archives
from caseorg_core.documents.models import DocumentVersion, FamilyLink

from ..models import SourceMessageOccurrence
from . import family


def _skip(info, counts):
    try:
        path = archives.member_path(info.orig_filename)
    except archives.ArchiveRefused:
        return "Unsafe member path"
    if len(info.filename) > 200 or str(path) != info.filename or "\\" in info.filename:
        return "Ambiguous or overlong member path"
    if counts[info.filename] != 1:
        return "Duplicate member path"
    if info.flag_bits & 1:
        return "Encrypted member"
    mode = stat.S_IFMT(info.external_attr >> 16)
    if mode and mode != stat.S_IFREG:
        return "Member is not a regular file"
    if path.parent.name == "tmp":
        return "Maildir temporary delivery"
    if path.parent.name not in ("cur", "new"):
        return "Outside a Maildir cur or new directory"
    if info.file_size > archives.MAX_MEMBER_BYTES:
        return "Message exceeds the import size limit"
    if info.file_size > 1024 * 1024 and info.file_size > archives.MAX_RATIO * max(1, info.compress_size):
        return "Expansion ratio exceeds the import limit"
    return ""


def _store(user, acquisition, version, options, info, data, outcome):
    from .ingest import process_email

    locator = info.filename
    # Replays on another replica must resolve the same member, regardless of local database keys.
    key = hashlib.sha256(f"{acquisition.request_id}\0{locator}".encode()).hexdigest()
    name = PurePosixPath(locator).name[:175] + ".eml"
    with transaction.atomic():
        DocumentVersion.objects.select_for_update().get(pk=version.pk)
        result = family.import_child(
            user=user, data=data, filename=name, parent_acquisition=acquisition,
            proceeding=options.proceeding, request_id="md-" + key[:60],
            attach_to=family.existing_child(version, locator), synthetic=version.evidence_item.is_synthetic,
            fallback_kind=DocumentVersion.Kind.EMAIL,
        )
        if result.version.kind != DocumentVersion.Kind.EMAIL:
            raise ValueError("Member is not an email")
        family.link_child(parent_version=version, result=result, role=FamilyLink.Role.ARCHIVE_MEMBER,
                          locator=locator, filename=name)
        msg = process_email(user=user, acquisition=result.acquisition, version=result.version, options=options,
                            outcome=outcome, occurrence={
                                "native": True, "derivation": SourceMessageOccurrence.Derivation.ARCHIVE_MEMBER,
                                "archive_acquisition": acquisition, "archive_locator": locator,
                            })
    return result.acquisition.evidence_item.label, msg


def process_snapshot(*, user, acquisition, version, options, outcome):
    report = {"imported": [], "skipped": [], "failed": []}
    outcome.maildir = report
    try:
        with zipfile.ZipFile(version.blob.path) as archive:
            entries = archive.infolist()
            if len(entries) > archives.MAX_MEMBERS or sum(i.file_size for i in entries) > archives.MAX_TOTAL_BYTES:
                raise ValueError("Snapshot exceeds the archive import limits")
            counts = Counter(i.filename for i in entries)
            for info in entries:
                if info.is_dir():
                    continue
                reason = _skip(info, counts)
                if reason:
                    report["skipped"].append({"path": info.filename, "reason": reason})
                    continue
                try:
                    data = archive.read(info)
                    header = data[:65536].replace(b"\r\n", b"\n").split(b"\n\n", 1)[0]
                    if not any(b":" in line and line[:1].isalpha() for line in header.splitlines()):
                        raise ValueError("Missing message headers")
                    label, msg = _store(user, acquisition, version, options, info, data, outcome)
                    outcome.messages.append(label)
                    if msg.parse_status != "parsed":
                        report["failed"].append({"path": info.filename, "reason": msg.parse_message or msg.parse_status})
                    else:
                        report["imported"].append({"path": info.filename, "label": label})
                except (OSError, EOFError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
                    report["failed"].append({"path": info.filename, "reason": str(exc)[:200]})
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        report["failed"].append({"path": version.original_name, "reason": str(exc)[:200]})
    outcome.errors.extend(f"{r['path']}: {r['reason']}" for r in report["failed"])
    outcome.parse_status = "partial" if outcome.errors or report["skipped"] else "parsed"
    outcome.parse_message = ", ".join(f"{len(rows)} {key}" for key, rows in report.items())
