"""Anchors and source comments API. Every read and write is scoped to the proceeding in the URL."""

import uuid

from django.db.models import Max
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.reading import is_spreadsheet
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy
from caseorg_core.transcripts import places

from . import media, ocr_review, review_state, services
from .models import Anchor, SourceComment


class SegmentIn(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, required=False)
    block = serializers.CharField(max_length=200, required=False)
    start = serializers.IntegerField(min_value=0)
    end = serializers.IntegerField(min_value=0)

    def validate(self, data):
        if ("page" in data) == ("block" in data):
            raise serializers.ValidationError("Each segment names exactly one of page or block.")
        return data


class InlineAnchorIn(serializers.Serializer):
    """One of: page+start+end, block+start+end, segments[], or page+rect (+description).

    `units` says how start/end count: "codepoint" (default, server convention)
    or "utf16" (a JS string index; converted on the server against the stored text)."""

    run_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    page = serializers.IntegerField(min_value=1, required=False)
    block = serializers.CharField(max_length=200, required=False)
    start = serializers.IntegerField(min_value=0, required=False)
    end = serializers.IntegerField(min_value=0, required=False)
    segments = SegmentIn(many=True, required=False)
    rect = serializers.ListField(child=serializers.FloatField(), min_length=4, max_length=4, required=False)
    description = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    units = serializers.ChoiceField(["codepoint", "utf16"], required=False, default="codepoint")
    # Audio and video: [start, end] in seconds (citations.media)
    time = serializers.ListField(child=serializers.FloatField(min_value=0, max_value=10**6), min_length=2,
                                 max_length=2, required=False)

    def validate(self, data):
        has_range = "start" in data or "end" in data
        modes = sum([bool(data.get("segments")), has_range, "rect" in data, "time" in data])
        if modes != 1:
            raise serializers.ValidationError(
                "Send exactly one of: page/block+start+end, segments, page+rect, or time.")
        if "time" in data:
            if "page" in data or "block" in data or "run_id" in data:
                raise serializers.ValidationError("A time range names no page, section or reading.")
            return data
        if "rect" in data and "page" not in data:
            raise serializers.ValidationError("page is required.")
        if "rect" in data and "run_id" in data:
            raise serializers.ValidationError("run_id applies only to text selections.")
        if "rect" in data and "block" in data:
            raise serializers.ValidationError("A region is on a page, not a section.")
        if has_range and ("page" in data) == ("block" in data):
            raise serializers.ValidationError("Send exactly one of page or block with start and end.")
        if has_range and ("start" not in data or "end" not in data):
            raise serializers.ValidationError("start and end are both required.")
        return data


class AnchorIn(InlineAnchorIn):
    label = serializers.CharField(max_length=30)
    version = serializers.IntegerField(min_value=1)
    reuse = serializers.BooleanField(required=False, default=False)


def _create_anchor(version, data, user) -> Anchor:
    if "time" in data:
        return media.create_media_anchor(version=version, start=data["time"][0], end=data["time"][1],
                                         description=data.get("description", ""), user=user,
                                         reuse=data.get("reuse", False))
    if "rect" in data:
        return services.create_region_anchor(
            version=version, page=data["page"], rect=data["rect"],
            description=data.get("description", ""), user=user, reuse=data.get("reuse", False),
        )
    # Re-reading a CSV can change offsets while reusing the same row keys. Check
    # and pass through the exact run, even if a newer one finishes during the save.
    run = None
    if "run_id" in data:
        run = services.current_run(version)
        if run is None or run.pk != data["run_id"]:
            raise services.AnchorError("This reading has changed. Reload and select the passage again.", 409)
    raw = data.get("segments") or [
        {"page": data.get("page"), "block": data.get("block"), "start": data["start"], "end": data["end"]}
    ]
    return services.create_text_anchor(
        version=version, segments=[services.Segment(**s) for s in raw], user=user, units=data["units"], run=run,
        reuse=data.get("reuse", False),
    )


def anchor_in_scope(proceeding: Proceeding, anchor_id: int) -> Anchor:
    """The anchor, if its version is visible in this proceeding; otherwise 404."""
    anchor = Anchor.objects.select_related("version__evidence_item", "run").filter(id=anchor_id).first()
    if anchor is None:
        raise Http404("No such passage")
    scope.require_version(proceeding, anchor.version)
    return anchor


def _require_access(user, proceeding, version):
    if not policy.decide(user, proceeding, version=version, destination=policy.UI).allowed:
        raise Http404


@api_view(["POST"])
def anchors(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = AnchorIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    version = scope.version_or_404(proceeding, data["label"], data["version"])
    _require_access(request.user, proceeding, version)
    try:
        anchor = _create_anchor(version, data, request.user)
    except services.AnchorError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(services.anchor_payload(anchor), status=201)


@api_view(["GET"])
def anchor_detail(request: Request, code: str, anchor_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    anchor = anchor_in_scope(proceeding, anchor_id)
    _require_access(request.user, proceeding, anchor.version)
    # Set while a passage waits for a person after its document was read again. It still opens as it was cited.
    return Response({**services.anchor_payload(anchor), "review": review_state.waiting(proceeding, anchor)})


# ------------------------------------------------------------------ source comments


class CommentCreateIn(serializers.Serializer):
    anchor_id = serializers.IntegerField(min_value=1, required=False)
    anchor = InlineAnchorIn(required=False)
    body = serializers.CharField(max_length=10_000)
    category = serializers.ChoiceField(
        choices=SourceComment.Category.choices,
        default=SourceComment.Category.NOTE,
        required=False,
    )

    def validate_body(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Comment text cannot be empty.")
        return cleaned

    def validate(self, data):
        if ("anchor_id" in data) == ("anchor" in data):
            raise serializers.ValidationError("Provide either anchor_id or anchor.")
        return data


class CommentUpdateIn(serializers.Serializer):
    body = serializers.CharField(max_length=10_000, required=False)
    category = serializers.ChoiceField(choices=SourceComment.Category.choices, required=False)
    resolved = serializers.BooleanField(required=False)

    def validate_body(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Comment text cannot be empty.")
        return cleaned


class SaveAsNoteIn(serializers.Serializer):
    draft_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)


def _comment_payload(comment: SourceComment, code: str, *, blocks=None) -> dict:
    anchor = comment.anchor
    version = anchor.version
    return {
        "id": comment.id,
        "proceeding": code,
        "body": comment.body,
        "category": comment.category,
        "category_label": comment.get_category_display(),
        "resolved": comment.resolved,
        "saved_note_id": comment.saved_note_id,
        "saved_note_url": f"/c/{code}/drafts/{comment.saved_note_id}" if comment.saved_note_id else None,
        "created_by": comment.created_by.get_username() if comment.created_by_id else None,
        "created_at": comment.created_at,
        "updated_at": comment.updated_at,
        "anchor_id": anchor.id,
        "anchor": {
            "id": anchor.id,
            "kind": anchor.kind,
            "label": version.evidence_item.label,
            "version": version.number,
            "page_start": anchor.page_start,
            "page_end": anchor.page_end,
            "locator_label": services.spreadsheet_label(anchor, blocks=blocks),
            "quote": anchor.quote,
            **services.transcript_words(anchor),
            "description": anchor.description,
            "origin": anchor.origin,
            "segments": anchor.segments,
        },
    }


def _comment_in_scope(proceeding: Proceeding, comment_id: int) -> SourceComment:
    """Return the comment if it belongs to `proceeding` and its source version is still visible."""
    comment = (
        SourceComment.objects.select_related("anchor__version__evidence_item", "anchor__run", "created_by")
        .filter(id=comment_id, proceeding=proceeding)
        .first()
    )
    if comment is None:
        raise Http404("No such comment")
    scope.require_version(proceeding, comment.anchor.version)
    return comment


@api_view(["GET", "POST"])
def version_comments(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    _require_access(request.user, proceeding, version)

    if request.method == "GET":
        qs = SourceComment.objects.filter(
            proceeding=proceeding, anchor__version=version
        ).select_related("anchor__version__evidence_item", "anchor__version__blob", "created_by")
        blocks = None
        if is_spreadsheet(version):
            ids = {s["block_id"] for c in qs for s in c.anchor.segments if s.get("block_id")}
            blocks = SourceBlock.objects.filter(run__version=version).defer("words").in_bulk(ids)
        places.prime([c.anchor for c in qs])  # a transcript's words, looked up together
        return Response([_comment_payload(c, code, blocks=blocks) for c in qs])

    form = CommentCreateIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data

    if "anchor_id" in data:
        anchor = anchor_in_scope(proceeding, data["anchor_id"])
        if anchor.version_id != version.id:
            raise Http404("No such passage on this version")
    else:
        try:
            anchor = _create_anchor(version, data["anchor"], request.user)
        except services.AnchorError as exc:
            return Response({"detail": str(exc)}, status=exc.status)

    comment = SourceComment.objects.create(
        proceeding=proceeding,
        anchor=anchor,
        body=data["body"],
        category=data.get("category", SourceComment.Category.NOTE),
        created_by=request.user,
    )
    comment = (
        SourceComment.objects.select_related("anchor__version__evidence_item", "anchor__version__blob", "created_by")
        .get(pk=comment.pk)
    )
    return Response(_comment_payload(comment, code), status=201)


@api_view(["PATCH", "DELETE"])
def comment_detail(request: Request, code: str, comment_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    comment = _comment_in_scope(proceeding, comment_id)
    _require_access(request.user, proceeding, comment.anchor.version)

    if request.method == "DELETE":
        comment.delete()
        return Response(status=204)

    form = CommentUpdateIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    update_fields: list[str] = []
    for field in ("body", "category", "resolved"):
        if field in data:
            setattr(comment, field, data[field])
            update_fields.append(field)
    if update_fields:
        update_fields.append("updated_at")
        comment.save(update_fields=update_fields)
    return Response(_comment_payload(comment, code))


@api_view(["POST"])
def comment_save_as_note(request: Request, code: str, comment_id: int) -> Response:
    from caseorg_core.drafts import policy as draft_policy
    from caseorg_core.drafts import services as draft_services
    from caseorg_core.drafts.models import DocumentSourceLink, WorkingDocument

    proceeding = get_object_or_404(Proceeding, code=code)
    comment = _comment_in_scope(proceeding, comment_id)
    _require_access(request.user, proceeding, comment.anchor.version)
    form = SaveAsNoteIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data

    anchor = comment.anchor
    version = anchor.version
    item = version.evidence_item
    pages = (services.passage_place(version, anchor, anchor.page_start, anchor.page_end)
             or draft_services.page_label(anchor.page_start, anchor.page_end))
    heading = " · ".join(p for p in [item.label, item.title, pages] if p)
    quote_text = anchor.quote or anchor.description or "(no text)"
    quote_lines = [f"> {ln}" for ln in quote_text.splitlines() if ln.strip()] or ["> (no text)"]
    citation = f"— {item.label} v{version.number}" + (f", {pages}" if pages else "")
    if anchor.origin == Anchor.Origin.OCR:
        citation += " (OCR text)"
    elif anchor.kind == Anchor.Kind.MEDIA and anchor.quote:
        citation += f" ({media.words_note(anchor)})"

    section_md = "\n".join([
        f"## {heading}",
        "",
        *quote_lines,
        "",
        citation,
        "",
        f"**{comment.get_category_display()}:** {comment.body.strip()}",
        "",
    ])

    link_spec = {
        "anchor": anchor,
        "version": version,
        "run": anchor.run,
        "page_start": anchor.page_start,
        "page_end": anchor.page_end or anchor.page_start,
        "origin": anchor.origin,
        "section_ref": heading[:300],
        "original_quote": anchor.quote,
    }

    draft_id = data.get("draft_id")
    if draft_id:
        doc = get_object_or_404(
            WorkingDocument.objects.select_related("proceeding", "head"),
            proceeding=proceeding,
            pk=draft_id,
        )
        if doc.format != WorkingDocument.Format.MARKDOWN:
            return Response({"detail": "Can only append a comment to a Markdown note."}, status=400)
        ev = draft_policy.Evaluator(request.user, proceeding)
        decision = ev.evaluate(doc.head, draft_policy.UI)
        if not decision.allowed:
            return Response({"detail": "This note is read-only because of a restricted source."}, status=403)
        existing_text = (doc.head.text if doc.head_id else "").rstrip("\n")
        new_content = f"{existing_text}\n\n{section_md}" if existing_text else section_md
        result = draft_services.save_content(
            document_id=doc.id,
            user=request.user,
            content=new_content,
            parent_number=doc.head.number,
            idempotency_key=uuid.uuid4().hex,
        )
        next_pos = (result.revision.links.aggregate(m=Max("position"))["m"] or 0) + 1
        DocumentSourceLink.objects.create(revision=result.revision, position=next_pos, **link_spec)
        status_code = 200
    else:
        title = ((data.get("title") or "").strip() or f"Note from {item.label} {pages}".strip())[:300]
        doc = draft_services.create_document(
            proceeding=proceeding,
            user=request.user,
            title=title,
            content=section_md,  # the title is kept, and shown, apart from the text
            origin=WorkingDocument.Origin.FROM_SOURCE,
            links=[{"position": 1, **link_spec}],
        )
        status_code = 201

    comment.saved_note_id = doc.id
    comment.save(update_fields=["saved_note_id", "updated_at"])
    return Response(
        {
            "comment": _comment_payload(comment, code),
            "draft_id": doc.id,
            "draft_title": doc.title,
            "url": f"/c/{code}/drafts/{doc.id}",
        },
        status=status_code,
    )


# ------------------------------------------------------------------ citation review after OCR changes


class OcrReviewSegmentIn(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    block = serializers.CharField(max_length=200, required=False, allow_null=True, allow_blank=True)
    start = serializers.IntegerField(min_value=0)
    end = serializers.IntegerField(min_value=0)

    def validate(self, data):
        has_page = data.get("page") is not None
        has_block = bool(data.get("block"))
        if has_page == has_block:
            raise serializers.ValidationError("Each segment names exactly one of page or block.")
        return data


class OcrReviewResolveIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=ocr_review.VALID_ACTIONS)
    run_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    segments = OcrReviewSegmentIn(many=True, required=False, allow_null=True)
    units = serializers.ChoiceField(["codepoint", "utf16"], required=False, default="codepoint")


@api_view(["GET"])
def ocr_citation_review_list(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    _require_access(request.user, proceeding, version)
    include_reviewed = request.query_params.get("include_reviewed", "").lower() in ("1", "true", "yes")
    return Response(
        ocr_review.list_affected_citations(
            proceeding,
            version,
            actor=request.user,
            include_reviewed=include_reviewed,
        )
    )


@api_view(["POST"])
def ocr_citation_review_resolve(request: Request, code: str, label: str, number: int, anchor_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    _require_access(request.user, proceeding, version)
    form = OcrReviewResolveIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        result = ocr_review.resolve_citation(
            proceeding,
            version,
            anchor_id,
            actor=request.user,
            action=data["action"],
            run_id=data["run_id"],
            segments=data.get("segments"),
            units=data["units"],
        )
    except services.AnchorError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(result)
