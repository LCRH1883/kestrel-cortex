"""Personal finding reviews and unresolved work drawn from the same scoped analysis views."""

from collections import Counter

from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .assessment_models import SourceAssessment
from .documents import scope
from .entity_queue import comparison_items, pending_pairs
from .documents.scope import visible_flags
from .flag_api import flag_item
from .places import readable_places
from .reports import finding_records, preview_token, readable_findings, verified_sources
from .review_models import FindingReview
from .timeline import readable_events

FINDING_QUEUES = ("pending", "scheduled", "reviewed")
FLAG_QUEUES = ("flags", "completed")
PAGE_SIZE = 20


class QueueFields(serializers.Serializer):
    queue = serializers.ChoiceField(choices=(*FINDING_QUEUES, *FLAG_QUEUES, "entities", "sources", "places", "events"),
                                    default="pending")
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)
    # A review date is a calendar day in the analyst's workspace, independent of the server clock.
    today = serializers.DateField(default=timezone.localdate)


class ReviewFields(serializers.Serializer):
    token = serializers.RegexField(r"^[a-f0-9]{64}$")
    note = serializers.CharField(max_length=1200, allow_blank=True, default="")
    next_on = serializers.DateField(allow_null=True, default=None)


def _version(finding, review):
    digest = preview_token(finding)
    version = preview_token([digest, review.reviewed_at.isoformat() if review else None])
    return digest, version


def _finding_item(finding, review, today):
    digest, version = _version(finding, review)
    current = review is not None and review.fingerprint == digest
    changed = review is not None and not current
    if current:
        due = review.next_on.isoformat() if review.next_on else None
    else:
        due = None if changed else finding["review_date"]
    queue = "scheduled" if due and due > today else "reviewed" if current and not due else "pending"
    flags = []
    if changed:
        flags.append("Changed since review")
    citations = finding["citations"]
    if any(c["role"] == "contradicts" for c in citations):
        flags.append("Contradicting evidence")
    if finding["repeats"]:
        flags.append("Repeated evidence")
    if any(c["reliability"] == "low" for c in citations):
        flags.append("Low reliability")
    if any(c["reliability"] == "unassessed" for c in citations):
        flags.append("Unassessed source")
    if finding["confidence"] in ("low", "unassessed"):
        flags.append("Low confidence" if finding["confidence"] == "low" else "Unassessed confidence")
    return {
        "id": finding["id"], "title": finding["title"], "finding": finding, "queue": queue,
        "token": version, "flags": flags, "due": due, "changed": changed,
        # A previous note may concern a citation since removed from this finding.
        "note": review.note if current else "", "reviewed_at": review.reviewed_at if current else None,
    }


def _finding_queue(inv, user, today):
    rows = readable_findings(inv, user).order_by("pk")
    decisions = {d.finding_id: d for d in FindingReview.objects.filter(analyst=user, finding__in=rows)}
    return [_finding_item(row, decisions.get(row["id"]), today) for row in finding_records(inv, user, rows)]


def _unresolved(inv, user):
    sources = scope.originals(inv, user).filter(
        Q(assessment__isnull=True) | Q(assessment__rating=SourceAssessment.Rating.UNASSESSED)
    ).order_by("-pk").values("id", "title", "filename", "version", "created_at")
    places = readable_places(inv, user).filter(precision="unknown").order_by("title", "pk")
    events = readable_events(inv, user).filter(precision="unknown").order_by("title", "pk")
    flags = visible_flags(inv, user)
    return {
        "sources": sources, "places": places.values("id", "title"), "events": events.values("id", "title"),
        "flags": flags.filter(completed_at__isnull=True).order_by(F("due_on").asc(nulls_last=True), "-updated_at", "pk"),
        "completed": flags.filter(completed_at__isnull=False).order_by("-completed_at", "pk"),
    }


@never_cache
@api_view(["GET"])
def queues(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    form = QueueFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    kind = fields["queue"]
    findings = _finding_queue(inv, request.user, fields["today"].isoformat())
    unresolved = _unresolved(inv, request.user)
    grouped = Counter(row["queue"] for row in findings)
    counts = {queue: grouped[queue] for queue in FINDING_QUEUES}
    counts.update({queue: rows.count() for queue, rows in unresolved.items()})
    pairs = pending_pairs(inv, request.user)
    counts["entities"] = len(pairs)
    if kind == "entities":
        rows = pairs
    elif kind in FINDING_QUEUES:
        rows = [row for row in findings if row["queue"] == kind]
        if kind == "reviewed":
            rows.sort(key=lambda row: row["reviewed_at"], reverse=True)
        else:
            rows.sort(key=lambda row: (row["due"] or "9999-12-31", not row["changed"], -len(row["flags"]), row["id"]))
    else:
        rows = unresolved[kind]
    page = min(fields["page"], max(1, (counts[kind] + PAGE_SIZE - 1) // PAGE_SIZE))
    start = (page - 1) * PAGE_SIZE
    items = list(rows[start:start + PAGE_SIZE])
    if kind == "entities":
        items = comparison_items(inv, request.user, items)
    elif kind in FLAG_QUEUES:
        items = [flag_item(row) for row in items]
    return Response({"counts": counts, "page": page, "page_size": PAGE_SIZE, "items": items})


@never_cache
@api_view(["POST", "DELETE"])
@transaction.atomic
def review_finding(request, investigation_id, finding_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    rows = readable_findings(inv, request.user).filter(pk=finding_id)
    row = get_object_or_404(rows)
    form = ReviewFields(data=request.data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    decision = FindingReview.objects.filter(analyst=request.user, finding=row).first()
    finding, = finding_records(inv, request.user, rows)
    digest, version = _version(finding, decision)
    if version != fields["token"]:
        return Response({"detail": "The finding or its review changed. Refresh and inspect it again."}, status=409)
    if request.method == "DELETE":
        if decision:
            decision.delete()
        return Response(status=204)
    verified_sources((ref["anchor_id"] for ref in finding["citations"]), inv, request.user, for_report=False)
    FindingReview.objects.update_or_create(
        analyst=request.user, finding=row,
        defaults={"fingerprint": digest, "note": fields["note"], "next_on": fields["next_on"]},
    )
    return Response({"reviewed": True})
