"""Resolve an exact published reading for an already scoped document version."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review import policy

from .models import ExtractionRun


def pinned_reading(request, proceeding, version):
    if version.kind not in (DocumentVersion.Kind.PDF, DocumentVersion.Kind.DOCX):
        raise Http404
    if not policy.decide(request.user, proceeding, version=version, destination=policy.UI).allowed:
        raise Http404
    value = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(request.query_params["reading"])
    return get_object_or_404(version.extraction_runs.select_related("rendition__blob"),
                             pk=value, status=ExtractionRun.Status.READY)
