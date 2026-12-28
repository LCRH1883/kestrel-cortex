"""The comparison and its source choices go through the ordinary case UI scope."""

from collections import Counter

from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope
from caseorg_core.platform import document_intelligence as rollout
from caseorg_core.review import policy

from . import document_comparison as comparison

MAX_CHOICES = 40
MAX_RANKED = 8
SAMPLE_UNITS = 48
LABEL = serializers.CharField(max_length=80)
VERSION = serializers.IntegerField(min_value=1, max_value=2**31 - 1)


class ComparisonDisabled(APIException):
    status_code = 503
    default_detail = "Document comparison is disabled on this installation."
    default_code = "comparison_disabled"


def _proceeding(code):
    proceeding = get_object_or_404(Proceeding, code=code)
    if not rollout.enabled(rollout.Feature.COMPARISON):
        raise ComparisonDisabled
    return proceeding


def _allowed(actor, proceeding, version):
    return policy.decide(actor, proceeding, version=version, destination=policy.UI).allowed


def _choice(version):
    return {"label": version.evidence_item.label, "version": version.number, "name": version.original_name}


@never_cache
@api_view(["GET"])
def choices(request, code):
    proceeding = _proceeding(code)
    term = LABEL.run_validation(request.query_params["q"]) if "q" in request.query_params else ""
    query = scope.all_visible_versions(proceeding).filter(kind__in=comparison.SUPPORTED)
    if term:
        query = query.filter(evidence_item__label__icontains=term)
    versions = list(query.select_related("evidence_item").order_by("-id")[:MAX_CHOICES + 1])
    return Response({
        "versions": [_choice(v) for v in versions[:MAX_CHOICES] if _allowed(request.user, proceeding, v)],
        "limited": len(versions) > MAX_CHOICES,
    })


@never_cache
@api_view(["GET"])
def matches(request, code):
    proceeding = _proceeding(code)
    params = request.query_params
    reference = scope.version_or_404(proceeding, LABEL.run_validation(params.get("label")),
                                     VERSION.run_validation(params.get("version")))
    if reference.kind not in comparison.SUPPORTED or not _allowed(request.user, proceeding, reference):
        raise Http404("No such version")
    query = (scope.all_visible_versions(proceeding).filter(kind__in=comparison.SUPPORTED)
             .exclude(pk=reference.pk).select_related("evidence_item").order_by("-id"))
    exact = list(query.filter(blob_id=reference.blob_id)[:MAX_CHOICES + 1])
    candidates = list(query.exclude(blob_id=reference.blob_id)[:MAX_RANKED + 1])

    def sample(v):
        rows, _ = comparison.passages(current_run(v), v.kind, limit=SAMPLE_UNITS)
        return Counter(p.key for p in rows)

    needle = sample(reference)
    query_terms = comparison.shingles(needle)
    ranked = []
    if needle:
        for candidate in candidates[:MAX_RANKED]:
            if _allowed(request.user, proceeding, candidate):
                other = sample(candidate)
                shared, score = comparison.overlap(needle, other)
                # Very short fragments cannot qualify a version by containment alone.
                contained = None
                if len(query_terms) >= 5:
                    contained = len(query_terms & comparison.shingles(other)) / len(query_terms)
                if score is not None and ((shared >= 2 and score >= .55) or (contained or 0) >= .8):
                    ranked.append((score, contained, candidate))
    ids = [reference.pk, *(v.pk for v in exact[:MAX_CHOICES]), *(v.pk for _, _, v in ranked)]
    visible = set(scope.all_visible_versions(proceeding).filter(pk__in=ids).values_list("pk", flat=True))
    if reference.pk not in visible or not _allowed(request.user, proceeding, reference):
        raise Http404("No such version")
    return Response({
        "exact": [_choice(v) for v in exact[:MAX_CHOICES]
                  if v.pk in visible and _allowed(request.user, proceeding, v)],
        "similar": [{**_choice(v), "overlap": score, "containment": contained}
                    for score, contained, v in sorted(
                        ranked, key=lambda item: (-max(item[0], item[1] or 0), -item[0], -item[2].pk)
                    )
                    if v.pk in visible and _allowed(request.user, proceeding, v)],
        "exact_limited": len(exact) > MAX_CHOICES,
        "sampled_up_to": MAX_RANKED,
        "sampled_passages": SAMPLE_UNITS,
    })


@never_cache
@api_view(["GET"])
def compare(request, code):
    proceeding = _proceeding(code)
    params = request.query_params
    references = [(LABEL.run_validation(params.get(side)), VERSION.run_validation(params.get(f"{side}_version")))
                  for side in ("left", "right")]
    versions = scope.versions_or_404(proceeding, references)
    if not all(_allowed(request.user, proceeding, version) for version in versions):
        raise Http404("No such version")
    if versions[0].pk == versions[1].pk:
        raise serializers.ValidationError({"detail": "Select two different evidence versions."})
    if any(v.kind not in comparison.SUPPORTED for v in versions):
        raise serializers.ValidationError({"detail": "Choose PDF or Word document versions."})

    identical = versions[0].blob.sha256 == versions[1].blob.sha256
    runs = [current_run(v) for v in versions]
    sources = [{**_choice(v), "reading": run.pk if run else None, "generation": run.generation if run else None}
               for v, run in zip(versions, runs, strict=True)]
    changes, count, overlap, limited = [], 0, None, False
    if not identical:
        (left, limited_left), (right, limited_right) = [
            comparison.passages(run, v.kind) for v, run in zip(versions, runs, strict=True)]
        if left and right:
            changes, count, overlap = comparison.compare(left, right)
        limited = limited_left or limited_right or count > len(changes)

    # Scope and policy can change while the selected readings are being compared.
    if (scope.all_visible_versions(proceeding).filter(pk__in=[v.pk for v in versions]).count() != 2
            or not all(_allowed(request.user, proceeding, v) for v in versions)):
        raise Http404("No such version")
    return Response({
        "pair": ":".join(str(pk) for pk in sorted(v.pk for v in versions)),
        "left": sources[0], "right": sources[1], "identical_bytes": identical,
        "compared": overlap is not None, "overlap": overlap, "limited": limited,
        "changes": changes, "change_count": count,
    })
