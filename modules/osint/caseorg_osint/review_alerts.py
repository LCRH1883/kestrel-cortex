"""Alert counts for the active investigation and the personal investigation index."""

from collections import Counter

from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .documents import scope
from .flag_api import visible_flags
from .local_search import visible_hits
from .reports import findings_with_visible_citations
from .models import Finding, FindingReview, SearchHit
from .review import policy


class SummaryFields(serializers.Serializer):
    today = serializers.DateField(default=timezone.localdate)


def due_findings(user, today):
    decisions = FindingReview.objects.filter(finding_id=OuterRef("pk"), analyst=user)
    findings = Finding.objects.filter(investigation__in=policy.open_investigations(user)).filter(
        Exists(decisions.filter(next_on__lte=today)) | (Q(review_date__lte=today) & ~Exists(decisions))
    )
    # Bind each citation's access check to the finding's own investigation even in an aggregate.
    # The acquisition scope is nested under the source anchor, then the finding citation.
    allowed = scope.source_anchors(OuterRef(OuterRef("finding__investigation_id")), user)
    return findings_with_visible_citations(findings, allowed)


def due_flags(inv, user, today):
    return visible_flags(inv, user).filter(completed_at__isnull=True, due_on__lte=today)


@never_cache
@api_view(["GET"])
def alerts(request):
    form = SummaryFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    today = form.validated_data["today"]
    user = request.user
    # Keep the index to three aggregate queries. Both the source and its search must belong
    # to the same accessible investigation. No text, notes or source identifiers are returned.
    inv = OuterRef("acquisition__investigation_id")
    hits = visible_hits(inv, user).filter(Q(state=SearchHit.State.NEW) | Q(follow_up_on__lte=today))
    counts = Counter()
    for rows, field in ((hits, "acquisition__investigation_id"), (due_flags(inv, user, today), "acquisition__investigation_id"),
                        (due_findings(user, today), "investigation_id")):
        for key, total in rows.values_list(field).annotate(total=Count("pk")):
            counts[key] += total
    return Response({"alerts": dict(counts)})
