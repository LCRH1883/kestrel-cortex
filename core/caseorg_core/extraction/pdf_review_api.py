"""The PDF preview API never exposes an unpublished reading outside its requesting scope."""

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import ocr_review
from caseorg_core.documents import scope
from caseorg_core.review import policy

from . import pdf_review, pdf_review_runtime
from .pdf_review_runtime import ReviewUnavailable


def _scope(request, code, label, number):
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    pdf_review.check_access(request.user, proceeding, version, destination=policy.UI)
    return proceeding, version


def _run_id(value):
    return serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(value)


def _preview(preview):
    return {"id": preview.pk, "engine": preview.engine, "page": preview.page, "state": preview.state,
            "error": preview.error or None}


def _unavailable(exc):
    data = {"detail": str(exc)}
    if isinstance(exc, pdf_review_runtime.ReviewLineIssue):
        data["review_line"] = exc.line
        if exc.suggestions:
            data["review_suggestion"] = exc.suggestions[0]
            data["review_conflicts"] = exc.suggestions
    return Response(data, status=409 if isinstance(exc, pdf_review.ReadingChanged) else 422)


@api_view(["GET", "POST"])
@never_cache
def pdf_reviews(request, code, label, number):
    proceeding, version = _scope(request, code, label, number)
    if request.method == "POST":
        engine = serializers.ChoiceField(choices=("layout", "ocr", "scan")).run_validation(request.data.get("engine"))
        page = serializers.IntegerField(min_value=1, max_value=pdf_review.MAX_PAGES).run_validation(
            request.data.get("page"),
        )
        retry_id = _run_id(request.data["retry"]) if "retry" in request.data else None
        try:
            preview = pdf_review.submit(request.user, proceeding, version, engine, page,
                                        _run_id(request.data.get("parent")), retry_id=retry_id)
        except ReviewUnavailable as exc:
            return _unavailable(exc)
        return Response(_preview(preview), status=202)
    parent = pdf_review.parent_for(version)
    local = policy.decide(request.user, proceeding, version=version, destination=policy.LOCAL_AI).allowed
    allowed = local and parent and parent.page_count and parent.page_count <= pdf_review.MAX_PAGES
    drafts = pdf_review.find_previews(request.user, proceeding, version).filter(parent=parent) if allowed else []
    history = pdf_review.restorable(parent).order_by("-generation").values("id", "generation", "status")[:20]
    return Response({
        "parent": parent.pk if parent else None,
        "engines": [engine for engine in ("layout", "ocr", "scan") if allowed and pdf_review_runtime.pack_for(engine)],
        "previews": [_preview(item) for item in drafts],
        "history": list(history),
    })


@api_view(["GET", "POST", "DELETE"])
@never_cache
def pdf_review_detail(request, code, label, number, review_id):
    proceeding, version = _scope(request, code, label, number)
    preview = get_object_or_404(pdf_review.find_previews(request.user, proceeding, version), pk=review_id)
    try:
        if request.method == "DELETE":
            pdf_review.discard(preview)
            return Response(status=204)
        if request.method == "POST":
            if "reread" in request.data:
                return _reread(preview, request.data["reread"], request.data.get("language", "en+ko"))
            choices = {key: request.data.get(key) for key in ("corrections", "transcript", "marks", "verified_words")}
            if "preview_marks" in request.data:
                if request.data["preview_marks"] is not True:
                    raise ValidationError({"detail": "Choose Preview markings to check this reading."})
                return Response(pdf_review.preview_marks(preview, **choices))
            if request.data.get("confirmed") is not True:
                raise ValidationError({"detail": "Confirm that you reviewed the proposed reading."})
            run = pdf_review.promote(preview, **choices)
            return Response({
                "run": run.pk,
                "generation": run.generation,
                "affected_citations": ocr_review.pending_count(proceeding, version, actor=request.user),
            })
        parent = pdf_review.inspect(preview)
        if preview.state != pdf_review.State.READY:
            return Response(_preview(preview))
        block = pdf_review._page(parent, preview.page)
        pdf_review.inspect(preview)
        return Response({
            **_preview(preview), "parent": parent.pk,
            "stored": {"text": block.text, "words": block.words, "origin": block.origin,
                       "marks": block.geometry.get("marks", {}),
                       **{key: value for key, value in block.geometry.get("pdf_review", {}).items()
                          if key in ("lines", "regions", "page_level")}},
            "proposed": preview.result,
        })
    except ReviewUnavailable as exc:
        return _unavailable(exc)


@never_cache
@api_view(["GET"])
def pdf_review_source(request, code, label, number, review_id):
    proceeding, version = _scope(request, code, label, number)
    preview = get_object_or_404(pdf_review.find_previews(request.user, proceeding, version), pk=review_id)
    try:
        page = pdf_review.source_page(preview)
    except ReviewUnavailable as exc:
        return _unavailable(exc)
    return HttpResponse(page, content_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="review-page-{preview.page}.pdf"',
        "Content-Security-Policy": "default-src 'none'",
        "X-Content-Type-Options": "nosniff",
    })


@api_view(["POST"])
@never_cache
def restore_pdf_reading(request, code, label, number):
    proceeding, version = _scope(request, code, label, number)
    if request.data.get("confirmed") is not True:
        raise ValidationError({"detail": "Confirm that you want the earlier reading as a new generation."})
    try:
        run = pdf_review.restore(request.user, proceeding, version, _run_id(request.data.get("parent")),
                                 _run_id(request.data.get("prior")))
    except ReviewUnavailable as exc:
        return _unavailable(exc)
    return Response({
        "run": run.pk,
        "generation": run.generation,
        "affected_citations": ocr_review.pending_count(proceeding, version, actor=request.user),
    })


def _reread(preview, line, language):
    from . import page_ocr, pdf_scan
    if language not in page_ocr.LINE_LANGUAGES:
        raise ValidationError({"detail": "Choose English, Korean, or both for the selected line."})
    if preview.state != pdf_review.State.READY or preview.engine != "scan":
        raise ReviewUnavailable("Select a ready scan.")
    pdf_review_runtime.require_pack("scan")
    lines = preview.result["lines"]
    index = serializers.IntegerField(min_value=0, max_value=len(lines) - 1).run_validation(line)
    boxes = []
    for row in lines:
        xs, ys = zip(*row["polygon"], strict=True)
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    target = boxes.pop(index)
    result = pdf_scan.read(pdf_review.source_page(preview), region=target, neighbours=boxes, language=language)
    pdf_review.inspect(preview)
    response = {"text": result["suggestion"]}
    if language != "en+ko":
        response["language"] = language
    return Response(response)
