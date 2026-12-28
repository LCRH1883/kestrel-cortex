"""Offline pattern suggestions over pinned source text. Only explicit approvals create observations."""
import re
from uuid import uuid5, NAMESPACE_URL

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .entity_service import from_anchor
from .original_models import SourceAnchor, SourcePage, VisualReading
from .recordings import MAX_MOMENT, media_type
from .transcription_models import TranscriptLine
from .visual_api import Selection as RegionSelection, pin_region


@never_cache
@api_view(["GET"])
def integrity(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id)
    source = scope.original(source_id, inv, request.user)
    try:
        with scope.verified_stream(source):
            state = "verified"
    except scope.SourceUnavailable:
        state = "unavailable"
    return Response({"state": state, "checked": timezone.now(), "sha256": source.sha256, "size": source.size})


NAME = r"[A-ZÀ-ÖØ-Þ][^\W\d_]{1,35}(?:['’-][^\W\d_]{1,25})?"
PATTERNS = {
    "email": r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,5}\b",
    "phone": r"(?<!\w)(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)|\d{2,4})[ .-]\d{3,4}[ .-]\d{3,4}\b",
    "address": r"\b\d{1,6}(?:[ \t]+[\w.'’-]{1,28}){1,5}[ \t]+(?i:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Drive|Dr|Way)\b",
    "company": r"\b(?:[A-Z][\w&.'’-]{0,35}[ \t]+){1,5}(?:Ltd|LLC|GmbH|Inc|Corp|Corporation|Limited|PLC)\b",
    "person": rf"\b{NAME}(?:[ \t]+{NAME}){{1,2}}\b",
}
MATCH = re.compile("|".join(f"(?P<{key}>{pattern})" for key, pattern in PATTERNS.items()))
KINDS = {"company": "organization", "person": "person", "address": "place", "email": "other", "phone": "other"}


READINGS = ("text", "ocr", "speech")


def _pages(sources, reading):
    if reading == "speech":
        return TranscriptLine.objects.filter(transcription__acquisition__in=sources).select_related("transcription")
    model = VisualReading if reading == "ocr" else SourcePage
    return model.objects.filter(acquisition__in=sources)


def _source_id(page):
    return page.transcription.acquisition_id if isinstance(page, TranscriptLine) else page.acquisition_id


def candidates(page, reading):
    for match in MATCH.finditer(page.text):
        yield {"reading": reading, "page_id": page.pk, "start": match.start(), "value": match.group(), "category": match.lastgroup,
               "page": page.number, "original": _source_id(page),
               "context": page.text[max(0, match.start() - 45):match.end() + 45]}


class Selection(serializers.Serializer):
    reading = serializers.ChoiceField(choices=READINGS, default="text")
    confirmed = serializers.BooleanField(default=False)
    page_id = serializers.IntegerField(min_value=1, max_value=2**63-1)
    start = serializers.IntegerField(min_value=0)
    value = serializers.CharField(max_length=240)
    category = serializers.ChoiceField(choices=list(KINDS))


@transaction.atomic
def approve(request, investigation_id):
    user = request.user
    inv = _investigation(user, investigation_id, lock=True)
    selection = Selection(data=request.data)
    selection.is_valid(raise_exception=True)
    fields = selection.validated_data
    reading = fields["reading"]
    if not fields.pop("confirmed") and reading != "text":
        raise serializers.ValidationError("Check the image or listen to the recording before approving.")
    page = get_object_or_404(_pages(scope.originals(inv, user), reading), pk=fields["page_id"])
    source = scope.original(_source_id(page), inv, user, lock=True)
    with scope.verified_stream(source):
        if not any(fields.items() <= row.items() for row in candidates(page, reading)):
            raise serializers.ValidationError("This suggestion no longer matches the original.")
    label, category = fields["value"], fields["category"]
    anchor = _pin(inv, user, source, page, reading, fields["start"], label)
    identifier = category in ("email", "phone")
    key = uuid5(NAMESPACE_URL, f"osint/suggestion/{inv.matter_id}/{anchor.pk}/{category}/{fields['start']}")
    entity, created = from_anchor(inv, user, anchor_id=anchor.pk, request_id=key, kind=KINDS[category], label=label,
                                  namespace=category if identifier else "", identifier=label if identifier else "")
    return Response({"id": entity.pk}, status=201 if created else 200)


def _pin(inv, user, source, page, reading, start, label):
    if reading == "ocr":
        index = page.text.count("\n", 0, start)
        if index >= len(page.lines) or label not in page.lines[index]["text"]:
            raise serializers.ValidationError("The original line cannot be located.")
        form = RegionSelection(data={**page.lines[index], "preview_sha256": page.preview_sha256})
        form.is_valid(raise_exception=True)
        anchor, _ = pin_region(inv, user, source, page.number, form.validated_data)
        if not anchor:
            raise serializers.ValidationError("The page changed. Review it again.")
        return anchor
    if reading == "speech":
        if not media_type(source.filename) or not 0 <= page.start < page.end <= MAX_MOMENT:
            raise serializers.ValidationError("Invalid recording interval.")
        criteria = dict(acquisition=source, kind="media", start=page.start, end=page.end)
    else:
        criteria = dict(acquisition=source, kind="text", page=page.number, start=start,
                        end=start + len(label), quote=label)
    prior = scope.source_anchors(inv, user).filter(**criteria).order_by("pk").first()
    return prior or SourceAnchor.objects.create(**criteria)


class Scan(serializers.Serializer):
    reading = serializers.ChoiceField(choices=READINGS, default="text")
    after = serializers.IntegerField(min_value=0, default=0, max_value=2**63-1)
    offset = serializers.IntegerField(min_value=0, default=0, max_value=2**31-1)
    original = serializers.IntegerField(min_value=1, required=False, max_value=2**63-1)


@never_cache
@api_view(["GET", "POST"])
def suggestions(request, investigation_id):
    if request.method == "POST":
        return approve(request, investigation_id)
    inv = _investigation(request.user, investigation_id)
    form = Scan(data=request.query_params)
    form.is_valid(raise_exception=True)
    params = form.validated_data
    sources = scope.originals(inv, request.user)
    if params.get("original"):
        sources = sources.filter(pk=params["original"])
    pages = _pages(sources, params["reading"]).filter(pk__gte=params["after"]).order_by("pk")
    items, checked, unavailable = [], set(), set()
    cursor = None
    for index, page in enumerate(pages[:26].iterator(chunk_size=2)):
        if index == 25:
            cursor = {"after": page.pk, "offset": 0}
            break
        source_id = _source_id(page)
        if source_id in unavailable:
            continue
        for row in candidates(page, params["reading"]):
            if page.pk == params["after"] and row["start"] < params["offset"]:
                continue
            if source_id not in checked:
                source = scope.original(source_id, inv, request.user)
                try:
                    with scope.verified_stream(source):
                        checked.add(source.pk)
                except scope.SourceUnavailable:
                    unavailable.add(source.pk)
                    break
            if len(items) == 40:
                cursor = {"after": page.pk, "offset": row["start"]}
                break
            items.append(row)
        if cursor:
            break
    return Response({"items": items, "next": cursor, "unavailable": len(unavailable)})
