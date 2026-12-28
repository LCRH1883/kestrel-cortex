"""Only expose explanations whose current and previously assessed sources are readable."""

from collections import Counter, defaultdict

from django.db.models import Exists, OuterRef
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException

from .documents.scope import originals, source_anchors
from .hypothesis_models import Hypothesis, HypothesisFinding, HypothesisSource
from .report_models import FindingCitation
from .reports import finding_records, preview_token, readable_findings, verified_sources


class HypothesisConflict(APIException):
    status_code = 409
    default_detail = "This hypothesis has changed. Reopen it before saving."


def _cited_findings(inv, user):
    citations = FindingCitation.objects.filter(finding_id=OuterRef("pk"))
    return readable_findings(inv, user).filter(Exists(citations))


def readable_hypotheses(inv, user):
    if not user.is_authenticated:
        return Hypothesis.objects.none()
    hidden_links = HypothesisFinding.objects.filter(hypothesis_id=OuterRef("pk")).exclude(
        finding_id__in=_cited_findings(inv, user),
    )
    hidden_sources = HypothesisSource.objects.filter(link__hypothesis_id=OuterRef("pk")).exclude(
        anchor_id__in=source_anchors(inv, user),
    )
    return Hypothesis.objects.filter(
        ~Exists(hidden_links), ~Exists(hidden_sources), investigation=inv, investigation__owner=user,
        retracted_at__isnull=True,
    )


def assessment_options(inv, user, ids=None):
    rows = _cited_findings(inv, user).order_by("pk")
    if ids is not None:
        if not ids:
            return {}
        rows = rows.filter(pk__in=ids)
    records = finding_records(inv, user, rows)
    options = {row["id"]: {**row, "token": preview_token(row)} for row in records}
    if ids is not None and options.keys() != ids:
        raise Http404
    return options


def _summary(row, findings):
    links = list(row.links.all())
    counts = Counter(link.role for link in links)
    return {
        "id": row.pk, "title": row.title, "confidence": row.confidence, "status": row.status,
        "rationale": row.rationale, "gaps": row.gaps, "revision": row.revision,
        "created_at": row.created_at, "updated_at": row.updated_at,
        "counts": {role: counts[role] for role in FindingCitation.Role.values},
        "changed": any(link.finding_token != findings[link.finding_id]["token"] for link in links),
    }


def hypothesis_summaries(inv, user):
    rows = list(readable_hypotheses(inv, user).prefetch_related("links").order_by("-updated_at", "-pk"))
    ids = {link.finding_id for row in rows for link in row.links.all()}
    findings = assessment_options(inv, user, ids)
    return [_summary(row, findings) for row in rows]


def _verify(inv, user, groups, verified):
    # Each finding is a bounded selection. An edit may replace every citation on it.
    for ids in groups:
        missing = ids.difference(verified)
        if missing:
            verified.update(verified_sources(missing, inv, user, for_report=False))


def verify_edit(inv, user, row, proposed):
    """Lock grants in a consistent order and verify both sides before replacing any links."""
    ids = {item["finding_id"] for item in proposed}
    previous, current = defaultdict(set), defaultdict(set)
    if row is not None:
        for finding_id, anchor_id in row.links.values_list("finding_id", "sources__anchor_id"):
            ids.add(finding_id)
            if anchor_id is not None:
                previous[finding_id].add(anchor_id)
    if not ids:
        return {}
    findings = _cited_findings(inv, user).filter(pk__in=ids)
    for finding_id, anchor_id in findings.values_list("pk", "citations__anchor_id"):
        current[finding_id].add(anchor_id)
    if current.keys() != ids:
        raise Http404
    groups = [*previous.values(), *current.values()]
    anchors = set().union(*groups)
    # Access changes lock acquisitions separately from the investigation.
    sources = source_anchors(inv, user).filter(pk__in=anchors).values("acquisition_id")
    grants = originals(inv, user).filter(pk__in=sources).order_by("pk").select_for_update(of=("self",))
    list(grants.values_list("pk", flat=True))
    verified = {}
    _verify(inv, user, groups, verified)
    return verified


def hypothesis_detail(inv, user, hypothesis_id, *, verified=None):
    rows = readable_hypotheses(inv, user).prefetch_related("links__sources")
    row = get_object_or_404(rows, pk=hypothesis_id)
    findings = assessment_options(inv, user, {link.finding_id for link in row.links.all()})
    links = []
    if verified is None:
        verified = {}
    for link in row.links.all():
        finding = findings[link.finding_id]
        previous = {source.anchor_id for source in link.sources.all()}
        current = {ref["anchor_id"] for ref in finding["citations"]}
        _verify(inv, user, (current, previous), verified)
        links.append({
            "finding_id": finding["id"], "finding": finding, "role": link.role, "note": link.note,
            "changed": link.finding_token != finding["token"],
            "previous_sources": [
                {"anchor_id": pk, "original_id": verified[pk].acquisition_id,
                 "filename": verified[pk].acquisition.filename, "locator": verified[pk].locator}
                for pk in sorted(previous - current)
            ],
        })
    return {**_summary(row, findings), "links": links}


def replace_links(row, inv, user, links):
    """Run after verify_edit while holding investigation and acquisition locks."""
    findings = assessment_options(inv, user, {item["finding_id"] for item in links})
    if any(item["token"] != findings[item["finding_id"]]["token"] for item in links):
        raise HypothesisConflict("A linked finding changed. Reopen the editor and check its evidence before saving.")
    row.links.all().delete()
    saved = HypothesisFinding.objects.bulk_create([
        HypothesisFinding(hypothesis=row, finding_id=item["finding_id"], role=item["role"],
                          note=item["note"], finding_token=item["token"])
        for item in links
    ])
    HypothesisSource.objects.bulk_create([
        HypothesisSource(link=link, anchor_id=citation["anchor_id"])
        for link in saved for citation in findings[link.finding_id]["citations"]
    ])
