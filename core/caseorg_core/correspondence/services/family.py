"""Children of a container (attachments, inline parts, attached messages, archive members).

Each child is an ordinary evidence item imported through documents.intake, so
it gets its own label, acquisition, grant and extraction job. Every
occurrence gets its own documents.FamilyLink, even when the bytes are shared.
Child request ids are derived from the parent acquisition and the locator,
so a retried import replays instead of duplicating.
"""

import hashlib
import io
import mimetypes
import re
import unicodedata

from caseorg_core.documents.intake import ImportMeta, ImportResult, import_file
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, FamilyLink

MAX_NAME = 180
FALLBACK_EXT = {
    "message/rfc822": ".eml",
    "message/global": ".eml",
    "text/plain": ".txt",
    "text/html": ".html",
    # Some platforms have no spreadsheet entries in their MIME database. These are
    # display names for unnamed attachments. Intake still validates the actual bytes.
    "text/csv": ".csv",
    "text/x-csv": ".csv",
    "application/csv": ".csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
}


def derive_request_id(prefix: str, acquisition_id: int, locator: str) -> str:
    digest = hashlib.sha256(f"{acquisition_id}:{locator}".encode()).hexdigest()[:40]
    return f"{prefix}-{digest}"


def part_request_id(parent: Acquisition, locator: str) -> str:
    """Keep MIME identities stable across replicas while replaying legacy local imports."""
    stable = hashlib.sha256(f"{parent.request_id}:{locator}".encode()).hexdigest()[:40]
    return f"mp2-{stable}"


def existing_part(parent: Acquisition, locator: str, item: EvidenceItem, *, blob_id=None, acquisitions=None):
    """Resolve a child of this acquisition, never the first receipt of the same bytes."""
    if acquisitions is None:
        acquisitions = Acquisition.objects.all()
    choices = acquisitions.filter(evidence_item=item).select_related("evidence_item")
    if blob_id is not None:
        choices = choices.filter(blob_id=blob_id)
    current = part_request_id(parent, locator)
    legacy = derive_request_id("mp", parent.pk, locator)
    found = {a.request_id: a for a in choices.filter(request_id__in=[current, legacy])}
    if current in found:
        return found[current]
    # A legacy key contains a machine-local PK. Never use it against conflicting provenance.
    previous = found.get(legacy)
    if previous and all(getattr(previous, field) == getattr(parent, field) for field in (
        "received_from", "received_on", "conditions", "origin_proceeding_id", "method",
    )):
        return previous
    return None


def sanitize_filename(raw: str, content_type: str, locator: str) -> str:
    """A storage-safe display name. Never a path: directories, drive letters and dot-names go."""
    name = unicodedata.normalize("NFC", raw or "")
    name = re.split(r"[\\/]", name)[-1]
    name = re.sub(r"^[A-Za-z]:", "", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = name.strip().lstrip(".").strip()
    if name in {"", ".", ".."}:
        ext = FALLBACK_EXT.get(content_type) or mimetypes.guess_extension(content_type or "") or ".bin"
        name = f"part-{locator.replace(':', '-')}{ext}"
    elif content_type in {"message/rfc822", "message/global"} and not name.lower().endswith(".eml"):
        name = f"{name}.eml"
    if len(name) > MAX_NAME:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: MAX_NAME - len(ext) - 1] + "." + ext) if dot and len(ext) <= 10 else name[:MAX_NAME]
    return name


def import_child(*, user, data: bytes, filename: str, parent_acquisition: Acquisition, proceeding, request_id: str,
                 attach_to: EvidenceItem | None, synthetic: bool, fallback_kind: str) -> ImportResult:
    """Import one child's decoded bytes with the same proceeding choice as its parent."""
    meta = ImportMeta(
        title=filename,
        method=parent_acquisition.method,
        received_from=parent_acquisition.received_from,
        received_on=parent_acquisition.received_on,
        conditions=parent_acquisition.conditions,
        origin_proceeding=parent_acquisition.origin_proceeding,
    )
    return import_file(
        user=user,
        stream=io.BytesIO(data),
        filename=filename,
        proceeding=proceeding,
        request_id=request_id,
        meta=meta,
        attach_to=attach_to,
        synthetic=synthetic,
        fallback_kind=fallback_kind,
        # Attachments and archive messages are the same kind of file as their parent: correspondence (COR-) for mail
        # imported as correspondence, evidence for an email file brought in as evidence.
        area=parent_acquisition.evidence_item.area,
    )


def link_child(*, parent_version: DocumentVersion, result: ImportResult, role: str, locator: str,
               filename: str) -> FamilyLink:
    """One FamilyLink per (parent version, locator). A later acquisition of the same parent reuses it."""
    existing = FamilyLink.objects.filter(parent_version=parent_version, locator=locator).first()
    if existing:
        return existing
    occurrence = FamilyLink.objects.filter(parent_version=parent_version).count() + 1
    return FamilyLink.objects.create(
        parent_version=parent_version,
        child_item=result.acquisition.evidence_item,
        child_version=result.version,
        child_acquisition=result.acquisition,
        role=role,
        locator=locator,
        filename=filename[:255],
        occurrence=occurrence,
    )


def existing_child(parent_version: DocumentVersion, locator: str) -> EvidenceItem | None:
    link = FamilyLink.objects.filter(parent_version=parent_version, locator=locator).select_related("child_item")
    first = link.first()
    return first.child_item if first else None
