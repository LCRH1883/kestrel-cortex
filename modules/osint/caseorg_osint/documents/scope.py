"""Scoped access to originals, pinned text and the excerpts that may leave the workspace."""

from hashlib import sha256
import os
from pathlib import Path
from time import monotonic

from django.conf import settings
from django.db import connection
from django.db.models import F, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, ValidationError

from caseorg_core.workspaces.vault import open_verified

from ..dataset_models import PublicDataset, PublicRecordRow
from ..models import Investigation
from ..original_models import SourceAnchor, SourcePage, VisualReading
from ..review import policy
from ..review_models import EvidenceFlag
from ..transcription_models import TranscriptLine


class SourceUnavailable(APIException):
    status_code = 409
    default_detail = "The preserved original could not be verified. Check the evidence vault."
    default_code = "source_unavailable"


def originals(investigation, user, *, for_report=False):
    return policy.readable_acquisitions(investigation, user, for_report=for_report).select_related(
        "collector", "investigation", "reading_fingerprint",
    ).defer("reading_fingerprint__passages")


def visible_flags(inv, user):
    return EvidenceFlag.objects.filter(
        Q(anchor__isnull=True) | Q(anchor__acquisition_id=F("acquisition_id")),
        acquisition__in=originals(inv, user), analyst=user,
    ).select_related("acquisition", "anchor__acquisition__public_dataset")


def search_originals(investigation, user, query, *, include_metadata=False):
    pages = SourcePage.objects.filter(acquisition_id=OuterRef("pk"), text__icontains=query).order_by("number")
    visual = VisualReading.objects.filter(acquisition_id=OuterRef("pk"), text__icontains=query).order_by("number")
    spoken = TranscriptLine.objects.filter(transcription__acquisition_id=OuterRef("pk"),
                                           text__icontains=query).order_by("start", "pk")
    match = Q(title__icontains=query) | Q(filename__icontains=query) | Q(publisher__icontains=query)
    if include_metadata:
        match |= Q(url__icontains=query) | Q(sha256__icontains=query) | Q(limitations__icontains=query)
    return originals(investigation, user).annotate(
        match_page=Subquery(pages.values("number")[:1]), match_visual=Subquery(visual.values("number")[:1]),
        match_transcript=Subquery(spoken.values("pk")[:1]),
    ).filter(match | Q(match_page__isnull=False) | Q(match_visual__isnull=False) | Q(match_transcript__isnull=False))


def original(source_id, investigation, user, *, lock=False, for_report=False):
    rows = originals(investigation, user, for_report=for_report)
    if lock:
        rows = rows.select_for_update(of=("self",))
    return get_object_or_404(rows, pk=source_id)


def worker_original(source_id, user, *, lock=False):
    """Recheck the queued actor and current access, in the same lock order as an interactive write."""
    rows = Investigation.objects.filter(acquisition=source_id, owner=user, owner__is_active=True, trashed_at__isnull=True)
    inv = (rows.select_for_update(of=("self",)) if lock else rows).first()
    if inv is None:
        return None, None
    scoped = originals(inv, user).filter(pk=source_id)
    return inv, (scoped.select_for_update(of=("self",)) if lock else scoped).first()


def original_path(matter_id, digest):
    # Both path components come from immutable database fields or a locally computed digest.
    return Path(settings.OSINT_VAULT_DIR) / str(matter_id) / "blobs" / digest[:2] / digest


# Files this process hashed lately, with the exact state of the file on disk. Any write to it changes its ctime.
_verified = {}
VERIFIED_SECONDS = 600


def _state(stream):
    info = os.fstat(stream.fileno())
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def verified_stream(source, *, recent=False):
    """Open bytes for an already-scoped acquisition and verify them on the open descriptor.

    `recent` is for playback, which opens one large recording many times: it accepts a check of the same
    unchanged file from the last minutes. Citations and reports always read every byte again.
    """
    path = original_path(source.investigation.matter_id, source.sha256)
    try:
        if recent:
            stream = path.open("rb")
            known = _verified.get(path)
            if known and known[0] == _state(stream) and monotonic() < known[1]:
                return stream
            stream.close()
        stream = open_verified(path, source.sha256, source.size)
        if recent:
            if len(_verified) >= 64:
                _verified.clear()
            _verified[path] = _state(stream), monotonic() + VERIFIED_SECONDS
        return stream
    except OSError as exc:
        raise SourceUnavailable() from exc


def source_anchors(investigation, user, *, for_report=False):
    return SourceAnchor.objects.filter(
        acquisition__in=policy.readable_acquisitions(investigation, user, for_report=for_report)
    ).select_related(
        "acquisition__investigation", "acquisition__collector", "acquisition__reading_fingerprint",
        "acquisition__public_dataset",
    ).defer("acquisition__reading_fingerprint__passages", "region_png")


def verify_anchor(anchor_or_id, investigation, user, *, for_report=False, verified_originals=None, archive_catalogs=None):
    anchor_id = getattr(anchor_or_id, "pk", anchor_or_id)
    rows = source_anchors(investigation, user, for_report=for_report)
    if for_report and connection.in_atomic_block:
        rows = rows.select_for_update(of=("acquisition",))
    anchor = get_object_or_404(rows, pk=anchor_id)
    key = (investigation.matter_id, anchor.acquisition.sha256, anchor.acquisition.size)
    if anchor.kind == "wacz":
        from ..wacz_anchors import capture_catalog, check_capture

        catalogs = {} if archive_catalogs is None else archive_catalogs
        if key not in catalogs:
            with verified_stream(anchor.acquisition) as stream:
                catalogs[key] = capture_catalog(stream)
            if verified_originals is not None:
                verified_originals.add(key)
        check_capture(anchor, catalogs[key].get(anchor.page))
    elif verified_originals is None or key not in verified_originals:
        with verified_stream(anchor.acquisition):
            if verified_originals is not None:
                verified_originals.add(key)
    if anchor.kind == "region":
        if not anchor.region_png or sha256(anchor.region_png).hexdigest() != (anchor.region or {}).get("sha256"):
            raise SourceUnavailable("The stored image region could not be verified.")
    if anchor.kind == "media" and (anchor.start is None or anchor.end is None or anchor.start >= anchor.end):
        raise SourceUnavailable("The cited moment of this recording is damaged.")
    if anchor.kind == "text":
        page = SourcePage.objects.filter(acquisition_id=anchor.acquisition_id, number=anchor.page).first()
        if (page is None or anchor.start is None or anchor.end is None
                or not 0 <= anchor.start < anchor.end <= len(page.text)
                or page.text[anchor.start:anchor.end] != anchor.quote):
            raise SourceUnavailable("The stored passage could not be verified against the pinned reading.")
    if anchor.kind == "csv":
        row = PublicRecordRow.objects.filter(dataset_id=anchor.acquisition_id, number=anchor.csv_record).select_related("dataset").first()
        column = anchor.csv_column
        if (row is None or (column is not None and not 0 <= column < len(row.values))
                or row.excerpt(column) != anchor.quote):
            raise SourceUnavailable("The saved citation could not be verified against its dataset record.")
    return anchor


def datasets(investigation, user):
    return PublicDataset.objects.filter(acquisition__in=originals(investigation, user)).select_related("acquisition")


def search_records(dataset, query):
    """Use the current edition's mapping for both browsing and saved searches on a scoped dataset."""
    matches = Q()
    for index in set(dataset.mapping.values()) - {None}:
        matches |= Q(**{f"values__{index}__icontains": query})
    return dataset.records.filter(matches) if matches else dataset.records.none()


def pin_record_cells(investigation, user, row, columns, *, verified_originals=None):
    """Reuse exact cell anchors while the caller holds the investigation lock in a transaction."""
    source = original(row.dataset_id, investigation, user, lock=True)
    checked = set() if verified_originals is None else verified_originals
    anchors = {}
    for column in dict.fromkeys(columns):
        quote = row.excerpt(column)
        if not quote.strip() or len(quote) > 2000:
            raise ValidationError({"row": "A mapped cell must contain 1–2,000 characters to use it as a citation."})
        cell = dict(acquisition=source, kind="csv", csv_record=row.number, csv_column=column)
        anchor = SourceAnchor.objects.filter(**cell).order_by("pk").first() or SourceAnchor.objects.create(**cell, quote=quote)
        anchors[column] = verify_anchor(anchor, investigation, user, verified_originals=checked)
    return anchors
