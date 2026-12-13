"""The PDF preview API never exposes an unpublished reading outside its requesting scope."""

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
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
    return Response({"detail": str(exc)}, status=409 if isinstance(exc, pdf_review.ReadingChanged) else 422)


@api_view(["GET", "POST"])
@never_cache
def pdf_reviews(request, code, label, number):
    proceeding, version = _scope(request, code, label, number)
    if request.method == "POST":
        engine = serializers.ChoiceField(choices=("layout", "ocr")).run_validation(request.data.get("engine"))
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
        "engines": [engine for engine in ("layout", "ocr") if allowed and pdf_review_runtime.pack_for(engine)],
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
            if request.data.get("confirmed") is not True:
                raise ValidationError({"detail": "Confirm that you reviewed the proposed reading."})
            run = pdf_review.promote(preview)
            return Response({"run": run.pk, "generation": run.generation})
        parent = pdf_review.inspect(preview)
        if preview.state != pdf_review.State.READY:
            return Response(_preview(preview))
        block = pdf_review._page(parent, preview.page)
        pdf_review.inspect(preview)
        return Response({
            **_preview(preview), "parent": parent.pk,
            "stored": {"text": block.text, "words": block.words, "origin": block.origin,
                       **{key: value for key, value in block.geometry.get("pdf_review", {}).items()
                          if key in ("lines", "regions")}},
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
    return Response({"run": run.pk, "generation": run.generation})
