"""Preserve WACZ packages as originals and replay from their verified bytes."""

from hashlib import sha256

from django.db import transaction
from django.http import Http404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import acquisitions
from .api import _investigation
from .browser_api import ImportFields
from .documents import scope
from .evidence_api import ReceiptSerializer
from .original_models import Acquisition
from .read_original import MAX_PAGES, TEXT_LIMIT
from .report_models import MAX_REPORT_FINDINGS
from .upload_limits import MAX_UPLOAD, UploadLimit, single_upload
from .wacz_anchors import is_archive_source
from .wacz_compare import compare_captures
from .wacz_format import WaczError, read_wacz
from .wacz_records import url_key
from .wacz_report_changes import preserve_changes, report_changes
from .wacz_render import read_wacz_page_text, render_wacz_page


def parse_archive(data):
    try:
        return read_wacz(data)
    except WaczError as exc:
        raise ValidationError({"file": str(exc)}) from exc


def archive_bytes(stream):
    data = stream.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise UploadLimit()
    return data


def page_metadata(page):
    return {"number": page.number, "url": page.url, "address_key": url_key(page.url),
            "title": page.title, "captured_at": page.captured_at, "inferred": page.inferred}


def archive_source(inv, user, source_id, *, lock=False):
    source = scope.original(source_id, inv, user, lock=lock)
    if not is_archive_source(source):
        raise Http404
    return source


def verified_archive(source):
    with scope.verified_stream(source) as stream:
        return parse_archive(archive_bytes(stream))


def archive_page(archive, number):
    if not 1 <= number <= len(archive.pages):
        raise Http404
    return archive.pages[number - 1]


def archive_metadata(archive, digest, size):
    return {
        "title": archive.title, "version": archive.version, "sha256": digest, "size": size,
        "page_count": len(archive.pages), "response_count": archive.response_count,
        "inferred_page_count": archive.inferred_page_count, "omitted_page_count": archive.omitted_page_count,
        "pages": [page_metadata(page) for page in archive.pages],
    }


def archive_reading(archive):
    # Keep the archive's page numbering even if a listed capture has no readable text.
    pages = []
    remaining = TEXT_LIMIT
    partial = archive.omitted_page_count > 0 or len(archive.pages) > MAX_PAGES
    for page in archive.pages[:MAX_PAGES]:
        if not remaining:
            partial = True
            break
        text, incomplete = read_wacz_page_text(archive, page)
        if incomplete or len(text) > remaining:
            partial = True
        pages.append(text[:remaining])
        remaining -= len(pages[-1])
    if not any(pages):
        return "unavailable", []
    return ("partial" if partial else "ready"), pages


@never_cache
@api_view(["POST"])
@parser_classes([MultiPartParser])
def archive_import(request, investigation_id, preview=False):
    investigation = _investigation(request.user, investigation_id)
    upload = single_upload(request, "Choose one WACZ archive.")
    data = archive_bytes(upload)
    digest = sha256(data).hexdigest()
    if not preview:
        form = ImportFields(data=request.data)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        if fields.pop("preview_sha256") != digest:
            return Response({"detail": "The archive changed. Preview the selected file again."}, status=409)
    archive = parse_archive(data)
    if preview:
        return Response(archive_metadata(archive, digest, len(data)))
    fields.update(kind=Acquisition.Kind.WACZ, title=fields.get("title") or archive.title[:240])
    upload.seek(0)
    receipt, created = acquisitions.capture(investigation, request.user, upload, fields, reading=archive_reading(archive))
    return Response(ReceiptSerializer(receipt).data, status=201 if created else 200)


@never_cache
@api_view(["GET"])
def archive_record(request, investigation_id, source_id, number=None):
    inv = _investigation(request.user, investigation_id)
    source = archive_source(inv, request.user, source_id)
    archive = verified_archive(source)
    if number is None:
        return Response(archive_metadata(archive, source.sha256, source.size))
    page = archive_page(archive, number)
    return Response({"page": page_metadata(page), **render_wacz_page(archive, page)})


class CompareFields(serializers.Serializer):
    other_original = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    other_page = serializers.IntegerField(min_value=1)


def capture_source(source, page):
    return {"original_id": source.pk, "title": source.title, "filename": source.filename,
            "version": source.version, "sha256": source.sha256, "page": page_metadata(page)}


def verified_pair(inv, user, source_id, number, fields, *, lock=False):
    other_id = fields["other_original"]
    other_number = fields["other_page"]
    left = archive_source(inv, user, source_id, lock=lock)
    right = left if other_id == source_id else archive_source(inv, user, other_id, lock=lock)
    if other_id == source_id and other_number == number:
        raise ValidationError({"other_page": "Choose a different capture to compare."})

    left_archive = verified_archive(left)
    left_page = archive_page(left_archive, number)
    right_archive = left_archive if other_id == source_id else verified_archive(right)
    right_page = archive_page(right_archive, other_number)
    return (left, left_archive, left_page), (right, right_archive, right_page)


@never_cache
@api_view(["GET"])
def archive_compare(request, investigation_id, source_id, number):
    inv = _investigation(request.user, investigation_id)
    fields = CompareFields(data=request.query_params)
    fields.is_valid(raise_exception=True)
    left, right = verified_pair(inv, request.user, source_id, number, fields.validated_data)
    source, archive, page = left
    other, other_archive, other_page = right
    result = compare_captures(archive, page, other_archive, other_page)
    choices = report_changes(inv, request.user, source, page, other, other_page, result)
    return Response({"left": capture_source(source, page), "right": capture_source(other, other_page),
                     "report_changes": [entry for _, entry in choices], **result})


class ChangeFields(CompareFields):
    change_key = serializers.RegexField(r"\A[a-f0-9]{64}\Z", required=False)
    change_keys = serializers.ListField(child=serializers.RegexField(r"\A[a-f0-9]{64}\Z"),
                                        min_length=1, max_length=MAX_REPORT_FINDINGS, required=False)

    def validate_change_keys(self, keys):
        if len(keys) != len(set(keys)):
            raise ValidationError("Select each archive change once.")
        return keys

    def validate(self, fields):
        if ("change_key" in fields) == ("change_keys" in fields):
            raise ValidationError("Provide either change_key or change_keys.")
        return fields


@never_cache
@api_view(["POST"])
@transaction.atomic
def archive_change_finding(request, investigation_id, source_id, number):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = ChangeFields(data=request.data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    left, right = verified_pair(inv, request.user, source_id, number, fields, lock=True)
    source, archive, page = left
    other, other_archive, other_page = right
    result = compare_captures(archive, page, other_archive, other_page)
    choices = report_changes(inv, request.user, source, page, other, other_page, result)
    by_key = {entry["key"]: (identity, entry) for identity, entry in choices}
    keys = fields["change_keys"] if "change_keys" in fields else [fields["change_key"]]
    if any(key not in by_key for key in keys):
        return Response({"detail": "The selected change does not match these captures. Refresh the comparison."},
                        status=409)
    ids, created = preserve_changes(inv, [by_key[key] for key in keys], left, right)
    return Response({"ids": ids} if "change_keys" in fields else {"id": ids[0]}, status=201 if created else 200)
