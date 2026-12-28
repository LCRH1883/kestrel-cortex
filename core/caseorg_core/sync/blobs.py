"""Blob sync (S2): which files may leave this installation, and resumable verified uploads into the vault.

Policy (``is_blob_sync_allowed``) — a file is refused when
- any item or copy using it is sealed (an active ``sealed`` restriction), whatever the case policy says;
- an item using it has a holding privilege state ("not for court") in a case whose
  ``SyncCasePolicy.allow_privileged_sync`` is off (the default, decision B6);
- every case using it is ``keep_local_only``; or
- nothing uses it at all (fail closed: an orphan file is never served).
Sealing and privilege come from ``review.policy`` (``active_restrictions``, ``current_assessments``), so
their meaning is defined in one place.

Uploads are write-once: bytes go to ``vault.tmp_dir()/sync_uploads``, are checked against the announced
SHA-256 and then committed with ``vault.commit``, which never overwrites a stored file.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from django.db.models import Q
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import vault
from caseorg_core.documents.models import Acquisition, Blob, CaseEvidence, DocumentVersion, UseGrant
from caseorg_core.drafts.models import RevisionRendition, WorkingRevision
from caseorg_core.extraction.models import Rendition
from caseorg_core.review import policy
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.platform import files

from .identity import uuids_for
from .models import SyncBlobUpload, SyncCasePolicy

SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_REL_RE = re.compile(
    r"^(?:(?:cases/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/)|(?:inbox/))?blobs/([0-9a-f]{2})/([0-9a-f]{2})/([0-9a-f]{64})$"
)
MAX_BATCH = 500


def is_sha256(value) -> bool:
    return isinstance(value, str) and bool(SHA256.match(value))


def safe_relative_path(relative_path: str | None, sha256: str) -> str | None:
    """Return ``relative_path`` if it is a valid vault blob path for ``sha256``, else None."""
    if not isinstance(relative_path, str) or not is_sha256(sha256):
        return None
    m = _SAFE_REL_RE.match(relative_path)
    if not m:
        return None
    a, b, tail = m.groups()
    if tail != sha256 or a != sha256[:2] or b != sha256[2:4]:
        return None
    return relative_path


# --------------------------------------------------------------------------- policy


def cases_of_items(item_ids: set[int]) -> dict[int, set[int]]:
    """{item id: proceeding ids} through approved grants and case membership."""
    out: dict[int, set[int]] = {i: set() for i in item_ids}
    grants = UseGrant.objects.filter(acquisition__evidence_item_id__in=item_ids, status=UseGrant.Status.APPROVED)
    for item_id, proceeding_id in grants.values_list("acquisition__evidence_item_id", "proceeding_id"):
        out[item_id].add(proceeding_id)
    for item_id, proceeding_id in CaseEvidence.objects.filter(evidence_item_id__in=item_ids).values_list(
        "evidence_item_id", "proceeding_id"
    ):
        out[item_id].add(proceeding_id)
    return out


def case_policies(proceeding_ids: set[int]) -> dict[int, SyncCasePolicy]:
    """{proceeding id: its policy}; a case without a stored policy gets the defaults."""
    uuids = uuids_for(Proceeding.objects.filter(pk__in=proceeding_ids))
    stored = {p.proceeding_uuid: p for p in SyncCasePolicy.objects.filter(proceeding_uuid__in=uuids.values())}
    return {pk: stored.get(uuids.get(pk)) or SyncCasePolicy() for pk in proceeding_ids}


def is_blob_sync_allowed(blob: Blob, user) -> bool:
    """May this file be sent to (another copy of the app used by) ``user``? See the module docstring."""
    if user is None or not getattr(user, "is_active", False):
        return False
    versions = set(DocumentVersion.objects.filter(blob=blob).values_list("id", flat=True))
    versions |= set(Rendition.objects.filter(blob=blob).values_list("source_version_id", flat=True))
    item_ids = set(Acquisition.objects.filter(blob=blob).values_list("evidence_item_id", flat=True))
    item_ids |= set(DocumentVersion.objects.filter(id__in=versions).values_list("evidence_item_id", flat=True))
    copies = {blob.pk} | set(DocumentVersion.objects.filter(id__in=versions).values_list("blob_id", flat=True))
    item_cases = cases_of_items(item_ids)
    derivative_cases = []
    for derivative in DocumentVersion.objects.filter(pk__in=versions, requires_parent_access=True):
        cases = Proceeding.objects.filter(pk__in=item_cases[derivative.evidence_item_id])
        allowed_cases = {
            case.pk for case in cases if policy.decide(user, case, version=derivative, destination=policy.UI).allowed
        }
        if not allowed_cases:
            return False
        derivative_cases.append(allowed_cases)
        source = derivative.parent
        while source is not None:
            versions.add(source.pk)
            copies.add(source.blob_id)
            source = source.parent if source.requires_parent_access else None
    draft_cases = set(WorkingRevision.objects.filter(blob=blob).values_list("document__proceeding_id", flat=True))
    draft_cases |= set(
        RevisionRendition.objects.filter(blob=blob).values_list("revision__document__proceeding_id", flat=True)
    )
    if not item_ids and not draft_cases:
        return False

    sealed = policy.active_restrictions().filter(category=Restriction.Category.SEALED)
    if sealed.filter(Q(item_id__in=item_ids) | Q(acquisition__blob_id__in=copies)).exists():
        return False

    holding = list(policy.current_assessments().filter(
        item_id__in=item_ids, state__in=PrivilegeAssessment.HOLDING
    ).filter(
        Q(version__isnull=True) | Q(version_id__in=versions),
        Q(acquisition__isnull=True) | Q(acquisition__blob_id__in=copies),
    ).values_list("item_id", "proceeding_id"))
    all_cases = draft_cases.union(*item_cases.values())
    if blob.proceeding_id:
        all_cases.add(blob.proceeding_id)
    policies = case_policies(all_cases | {pid for _, pid in holding if pid})
    if any(all(policies[case_id].keep_local_only for case_id in cases) for cases in derivative_cases):
        return False

    for item_id, proceeding_id in holding:
        # A case-scoped tag applies in that case; an unscoped one in every case using the item.
        cases = {proceeding_id} if proceeding_id else item_cases[item_id]
        if not cases or not all(policies[c].allow_privileged_sync for c in cases):
            return False

    return not all_cases or not all(policies[c].keep_local_only for c in all_cases)


def present_hashes(hashes: list[str]) -> set[str]:
    """The hashes whose bytes this installation holds (a Blob row and its file on disk)."""
    present = set()
    for blob in Blob.objects.filter(sha256__in=hashes):
        try:
            if blob.path.exists():
                present.add(blob.sha256)
        except Exception:  # noqa: BLE001 - an offline evidence drive counts as missing
            continue
    return present


# --------------------------------------------------------------------------- resumable uploads


class UploadError(Exception):
    """The upload cannot continue; the message is shown to the client."""


def uploads_dir() -> Path:
    d = vault.tmp_dir() / "sync_uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def upload_path(upload: SyncBlobUpload) -> Path:
    return uploads_dir() / upload.temp_filename


def start_upload(device, sha256: str, size: int, media_type: str) -> SyncBlobUpload:
    upload = SyncBlobUpload(device=device, sha256=sha256, expected_size=size, media_type=media_type[:127])
    upload.temp_filename = f"{upload.upload_id.hex}.part"
    upload_path(upload).touch(mode=0o600, exist_ok=False)
    upload.save(force_insert=True)
    return upload


def abort(upload: SyncBlobUpload) -> None:
    upload_path(upload).unlink(missing_ok=True)
    upload.delete()


def append(upload: SyncBlobUpload, stream, chunk_sha256: str | None) -> None:
    """Append one chunk at ``received_bytes`` and fsync. Raises UploadError (the upload is then aborted
    when it ran past its size; a bad chunk checksum only drops the chunk)."""
    start = upload.received_bytes
    room = upload.expected_size - start
    digest = hashlib.sha256()
    written = 0
    with open(upload_path(upload), "r+b") as out:
        out.seek(start)
        out.truncate()  # drop bytes of an earlier append that never got recorded
        for chunk in iter(lambda: stream.read(vault.CHUNK), b""):
            written += len(chunk)
            if written > room:
                break
            digest.update(chunk)
            out.write(chunk)
        overrun = written > room
        if not overrun:
            if chunk_sha256 is not None and digest.hexdigest() != chunk_sha256:
                out.truncate(start)
                raise UploadError("Chunk SHA-256 does not match the bytes received; send the chunk again.")
            out.flush()
            os.fsync(out.fileno())
    if overrun:
        abort(upload)
        raise UploadError("More bytes were sent than the announced size; start the upload again.")
    upload.received_bytes = start + written
    upload.save(update_fields=["received_bytes", "updated_at"])


def finish(upload: SyncBlobUpload) -> Blob:
    """Verify the whole file and commit it to the vault (write-once). Raises UploadError on a mismatch."""
    path = upload_path(upload)
    digest = vault.sha256_of(path)
    if digest != upload.sha256:
        abort(upload)
        raise UploadError("SHA-256 mismatch: the file received is not the file announced.")
    temp = vault.TempFile(path=path, sha256=digest, size=upload.expected_size)
    missing_rows = [
        b for b in Blob.objects.filter(sha256=digest, volume__isnull=True)
        if not b.path.exists()
    ]
    if missing_rows:
        # The row exists but its file was lost: put the verified bytes back (nothing is overwritten).
        first = missing_rows[0]
        first.path.parent.mkdir(parents=True, exist_ok=True)
        files.store(path, first.path)
        for extra in missing_rows[1:]:
            extra.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_copy = vault.tmp_dir() / f"sync-restore-{upload.upload_id.hex}.part"
            try:
                tmp_copy.write_bytes(first.path.read_bytes())
                files.store(tmp_copy, extra.path)
            finally:
                tmp_copy.unlink(missing_ok=True)
        blob = first
    else:
        blob, _ = vault.commit(temp, upload.media_type)
    upload.completed_at = timezone.now()
    upload.save(update_fields=["completed_at", "updated_at"])
    return blob
