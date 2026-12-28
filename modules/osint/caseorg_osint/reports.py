"""Resolve findings and assemble the recipient-visible snapshot under current source permissions."""

import hashlib
import json

from django.db.models import Exists, OuterRef
from django.http import Http404
from rest_framework.exceptions import ValidationError

from .assessment_models import assessment_map
from .documents.scope import source_anchors, verify_anchor
from .repeat_evidence import REASON_LABELS, repeat_groups, whole_file_passages
from .report_figures import figures
from .report_models import Finding, FindingCitation, ReportRevision


def visible_revisions(investigation, user):
    """Use frozen citations, even when the current finding has since changed."""
    rows = list(ReportRevision.objects.filter(investigation=investigation).defer("pdf").order_by("-pk"))
    anchor_ids = {s["anchor_id"] for row in rows for s in row.manifest["sources"]}
    allowed = set(source_anchors(investigation, user, for_report=True).filter(pk__in=anchor_ids)
                  .values_list("pk", flat=True))
    return [row for row in rows if all(s["anchor_id"] in allowed for s in row.manifest["sources"])]


def verified_sources(anchor_ids, investigation, user, *, for_report):
    """Check access for every citation and hash each distinct set of bytes once per request."""
    unique_ids = set(anchor_ids)
    if len(unique_ids) > 80:
        raise ValidationError("Choose up to 80 distinct citations for one report.")
    eligible = source_anchors(investigation, user, for_report=for_report)
    rows = list(eligible.filter(pk__in=unique_ids).order_by("acquisition_id", "pk").values_list(
        "pk", "acquisition__sha256", "acquisition__size", "kind", "region",
    ))
    if len(rows) != len(unique_ids):
        raise Http404("A cited source is unavailable for this audience.")
    if sum(size for _, size in {(row[1], row[2]) for row in rows}) > 4 * 1024 ** 3:
        raise ValidationError("Choose originals totaling up to 4 GiB for one report.")
    regions = [row[4] for row in rows if row[4]]
    if (sum(box["byte_count"] for box in regions) > 24 * 1024**2
            or sum(box["width"] * box["height"] for box in regions) > 24_000_000):
        raise ValidationError("Choose smaller regions or split the visual citations between reports.")
    checked = set()
    catalogs = {}
    # A passage or whole-file reference can share a WACZ original with a pinned visit.
    # Check visits first so their verified stream supplies both the archive catalog and hash.
    rows.sort(key=lambda row: row[3] != "wacz")
    return {pk: verify_anchor(pk, investigation, user, for_report=for_report, verified_originals=checked,
                              archive_catalogs=catalogs)
            for pk, *_ in rows}


def findings_with_visible_citations(rows, allowed):
    hidden = FindingCitation.objects.filter(finding_id=OuterRef("pk")).exclude(anchor_id__in=allowed)
    return rows.filter(~Exists(hidden))


def readable_findings(investigation, user):
    return findings_with_visible_citations(
        Finding.objects.filter(investigation=investigation), source_anchors(investigation, user),
    )


def finding_repeats(anchors, assessments, whole_passages=None):
    groups = repeat_groups((anchor.acquisition for anchor in anchors), anchors, assessments, whole_passages=whole_passages)
    # Multiple passages can match for the same pair. Only the report appendix addresses each passage separately.
    memberships = dict.fromkeys((group["reason"], tuple(group["original_ids"])) for group in groups)
    return [{"reason": reason, "label": REASON_LABELS[reason], "original_ids": list(ids)}
            for reason, ids in memberships]


def finding_record(finding, anchors, assessments, whole_passages):
    links = []
    cited = []
    for citation in finding.citations.all():
        anchor = anchors.get(citation.anchor_id)
        if anchor is None:
            raise Http404
        cited.append(anchor)
        links.append({
            "anchor_id": anchor.pk, "role": citation.role, "original_id": anchor.acquisition_id,
            **({"capture_side": citation.capture_side} if citation.capture_side else {}),
            "filename": anchor.acquisition.filename, "locator": anchor.locator,
            "reliability": assessments[anchor.acquisition_id]["rating"],
        })
    return {
        "id": finding.pk, "title": finding.title, "body": finding.body,
        "confidence": finding.confidence, "rationale": finding.rationale, "citations": links,
        "review_date": finding.review_date.isoformat() if finding.review_date else None,
        "repeats": finding_repeats(cited, assessments, whole_passages),
    }


def finding_records(investigation, user, rows):
    rows = list(rows.prefetch_related("citations"))
    anchor_ids = {cite.anchor_id for row in rows for cite in row.citations.all()}
    anchors = source_anchors(investigation, user).in_bulk(anchor_ids)
    assessments = assessment_map({a.acquisition_id for a in anchors.values()})
    whole_passages = whole_file_passages(anchors.values())
    return [finding_record(row, anchors, assessments, whole_passages) for row in rows]


def source_entry(anchor, number, rating):
    original = anchor.acquisition
    return {
        "number": number, "anchor_id": anchor.pk, "original_id": original.pk,
        "filename": original.filename, "sha256": original.sha256,
        "source_url": anchor.archive_url if anchor.kind == "wacz" else original.url,
        "version": original.version,
        "captured_at": (anchor.archive_captured_at if anchor.kind == "wacz" else original.captured_at).isoformat(),
        "reliability": rating,
        "publisher": original.publisher, "published_at": original.published_at.isoformat() if original.published_at else None,
        "locator": anchor.locator, "excerpt": anchor.quote,
        **({"region": anchor.region} if anchor.kind == "region" else {}),
    }


def report_repeats(anchors, assessments, sources):
    first_number = {}
    for entry in sources.values():
        first_number.setdefault(entry["original_id"], entry["number"])
    result = []
    for group in repeat_groups((a.acquisition for a in anchors.values()), anchors.values(), assessments):
        if "anchor_ids" in group:
            numbers = [sources[anchor_id]["number"] for anchor_id in group["anchor_ids"]]
        else:
            numbers = [first_number[original_id] for original_id in group["original_ids"]]
        reason = group["reason"]
        result.append({"reason": reason, "label": REASON_LABELS[reason], "source_numbers": sorted(numbers)})
    return result


def report_manifest(investigation, user, title, finding_ids, *, region_images=None, template="standard", summary=""):
    found = readable_findings(investigation, user).prefetch_related("citations").in_bulk(finding_ids)
    if len(found) != len(finding_ids):
        raise Http404("A selected finding is unavailable.")
    anchors = verified_sources(
        (citation.anchor_id for row in found.values() for citation in row.citations.all()),
        investigation, user, for_report=True,
    )
    characters = len(summary) + sum(len(row.body) + len(row.rationale) for row in found.values())
    if characters + sum(len(anchor.quote) for anchor in anchors.values()) > 120_000:
        raise ValidationError("Shorten the selection to 120,000 characters of findings and excerpts per report.")
    assessments = assessment_map({a.acquisition_id for a in anchors.values()})
    if region_images is not None:
        region_images.update((a.pk, bytes(a.region_png)) for a in anchors.values() if a.kind == "region")
    sources, findings = {}, []
    for finding_id in finding_ids:
        row = found[finding_id]
        citations = []
        for citation in row.citations.all():
            if citation.anchor_id not in sources:
                anchor = anchors[citation.anchor_id]
                sources[anchor.pk] = source_entry(anchor, len(sources) + 1, assessments[anchor.acquisition_id]["rating"])
            entry = {"number": sources[citation.anchor_id]["number"], "role": citation.role}
            if citation.capture_side:
                entry["capture_side"] = citation.capture_side
            citations.append(entry)
        if not citations:
            raise ValidationError("Each selected finding needs a cited original.")
        findings.append({
            "id": row.pk, "title": row.title, "body": row.body, "confidence": row.confidence,
            "rationale": row.rationale, "citations": citations,
            "review_date": row.review_date.isoformat() if row.review_date else None,
        })
    manifest = {"title": title, "findings": findings, "sources": list(sources.values()),
                "repeats": report_repeats(anchors, assessments, sources)}
    if summary:
        manifest["summary"] = summary
    if template != "standard":
        manifest.update(template=template, figures=figures(investigation, user, sources, template))
    return manifest


def preview_token(manifest):
    # Content address makes a retry of the same selection return the same frozen revision.
    data = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()
