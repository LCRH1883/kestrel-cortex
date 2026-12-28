"""Receive first/recurring captures and bind the write-once bytes to a durable receipt."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from caseorg_core.workspaces.vault import IntegrityFailure, UploadTooLarge, publish, stage

from .documents import scope
from .local_search import after_import
from .models import EvidenceReference
from .original_models import Acquisition, ReadingFingerprint, SourcePage
from .read_original import Reading, initial_reading
from .reading_fingerprint import passage_digests_v1, reading_digest_v1
from .review import policy
from .upload_limits import UploadLimit, original_limit


class CaptureConflict(APIException):
    status_code = 409
    default_detail = "This import ID was used for a different capture."


class StorageUnavailable(APIException):
    status_code = 503
    default_detail = "The evidence vault is unavailable. The upload can be retried."


def capture(investigation, user, upload, fields, *, reading=None, skip_duplicate=False):
    filename = Path(upload.name.replace("\\", "/")).name
    filename = "".join(c for c in filename if c.isprintable())[:255] or "original"
    directory = Path(settings.OSINT_VAULT_DIR) / str(investigation.matter_id)
    try:
        temp = stage(upload, directory / "tmp", original_limit(filename))
        try:
            return _record(investigation, user, filename, temp, fields, reading, skip_duplicate)
        finally:
            temp.discard()
    except UploadTooLarge as exc:
        raise UploadLimit() from exc
    except IntegrityFailure as exc:
        raise scope.SourceUnavailable() from exc
    except OSError as exc:
        raise StorageUnavailable() from exc


def _record(investigation, user, filename, temp, fields, reading, skip_duplicate):
    request_id = fields["request_id"]
    raw = json.dumps([filename, temp.sha256, fields], default=str, sort_keys=True)
    fingerprint = hashlib.sha256(raw.encode()).hexdigest()

    def retry(existing):
        if existing.request_fingerprint != fingerprint:
            raise CaptureConflict()
        existing = scope.original(existing.id, investigation, user)
        with scope.verified_stream(existing):
            return existing, False

    existing = policy.owned_acquisitions(investigation, user).filter(request_id=request_id).first()
    if existing:
        return retry(existing)

    reading = Reading(*reading) if reading is not None else initial_reading(temp.path, filename)
    status, pages = reading.status, reading.pages
    labels = reading.labels or [""] * len(pages)
    rows = reading.rows or [[]] * len(pages)
    digest = reading_digest_v1(pages) if status == "ready" else ""
    passages = passage_digests_v1(pages)
    with transaction.atomic():
        investigation = get_object_or_404(policy.open_investigations(user).select_for_update(), pk=investigation.pk)
        existing = policy.owned_acquisitions(investigation, user).filter(request_id=request_id).first()
        if existing:
            return retry(existing)
        if skip_duplicate:
            prior = scope.originals(investigation, user).filter(sha256=temp.sha256, size=temp.size).first()
            if prior:
                with scope.verified_stream(prior):
                    return prior, False
        previous = None
        source = None
        if fields.get("previous"):
            previous = scope.original(fields["previous"], investigation, user)
            if previous.kind != fields.get("kind", Acquisition.Kind.FILE):
                raise ValidationError({"previous": "Use the same import method for the next capture of this source."})
        if fields.get("source_reference"):
            source = get_object_or_404(EvidenceReference, investigation=investigation, pk=fields["source_reference"])
        elif previous:
            source = previous.source_reference
        series = previous.series if previous else uuid4()
        version = 1
        if previous:
            version = 1 + Acquisition.objects.filter(series=series, investigation=investigation).aggregate(
                last=Max("version")
            )["last"]
        publish(temp, scope.original_path(investigation.matter_id, temp.sha256), vault_root=Path(settings.OSINT_VAULT_DIR))
        receipt = Acquisition.objects.create(
            kind=fields.get("kind", Acquisition.Kind.FILE),
            investigation=investigation, previous=previous, source_reference=source, series=series, version=version,
            collector=user, filename=filename, title=fields.get("title") or (source.title if source else filename[:240]),
            url=fields.get("url") or (source.url if source else ""), publisher=fields.get("publisher", ""),
            limitations=fields.get("limitations", ""), captured_at=fields.get("captured_at") or timezone.now(),
            published_at=fields.get("published_at"), observed_at=fields.get("observed_at"),
            request_id=request_id, request_fingerprint=fingerprint, sha256=temp.sha256, size=temp.size,
            page_count=len(pages), text_status=status, reading_note=reading.note,
            attached_to_id=fields.get("attached_to"), attachment_part=fields.get("attachment_part", ""),
            origin_note=fields.get("origin_note", ""),
        )
        SourcePage.objects.bulk_create([
            SourcePage(acquisition=receipt, number=n, text=text, label=label, rows=marks)
            for n, (text, label, marks) in enumerate(zip(pages, labels, rows, strict=True), 1)
        ])
        if pages:
            ReadingFingerprint.objects.create(
                acquisition=receipt, digest=digest, passages=passages,
            )
        after_import(investigation, user)
        return receipt, True
