"""Resolve an exact published reading for an already scoped document version."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy

from .models import ExtractionRun


def pinned_reading(request, proceeding, version):
    if "anchor" in request.query_params:
        raise serializers.ValidationError("Choose a reading or a citation, not both.")
    if version.kind not in (DocumentVersion.Kind.PDF, DocumentVersion.Kind.DOCX):
        raise Http404
    if not policy.decide(request.user, proceeding, version=version, destination=policy.UI).allowed:
        raise Http404
    value = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(request.query_params["reading"])
    return get_object_or_404(version.extraction_runs.select_related("rendition__blob"),
                             pk=value, status=ExtractionRun.Status.READY)


def cited_reading(request, proceeding, version):
    """The exact text run, or the rendering of a region anchor. The caller has scoped the version."""
    from caseorg_core.citations.api import anchor_in_scope
    from caseorg_core.citations.services import PINNABLE

    identifier = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    anchor = anchor_in_scope(proceeding, identifier.run_validation(request.query_params["anchor"]))
    if anchor.version_id != version.pk or not policy.decide(
        request.user, proceeding, version=version, destination=policy.UI,
    ).allowed:
        raise Http404
    runs = ExtractionRun.readings().filter(version=version).select_related("rendition__blob")
    if anchor.run_id is not None:
        # Text sections can belong to a published reading that still needs review.
        statuses = PINNABLE if anchor.page_start is None else (ExtractionRun.Status.READY,)
        return get_object_or_404(runs, pk=anchor.run_id, status__in=statuses)
    # Page and region anchors can predate any text. They pin the displayed copy.
    if anchor.page_start is None:
        raise Http404
    run = runs.filter(status=ExtractionRun.Status.READY, rendition_id=anchor.rendition_id).order_by("-generation").first()
    if run is None and (anchor.rendition_id is not None or version.kind != DocumentVersion.Kind.PDF):
        raise Http404
    return run
