"""Explain direct evidence matches among the sources allowed for the current audience."""

from collections import defaultdict

from django.db.models import Q

from .documents import scope
from .original_models import ReadingFingerprint
from .reading_fingerprint import normalized_text, passage_digests_v1


REASON_LABELS = {
    "identical_file": "Identical file bytes",
    "matching_text": "Matching source text",
    "shared_text": "Matching passage in source text",
    "shared_passage": "Matching cited passage",
    "declared_origin": "Analyst-identified common origin",
    "capture_series": "Versions in the same capture series",
}


def _origin_key(value):
    value = normalized_text(value)
    # A URL path may be case-sensitive. Descriptive labels can vary in capitalization.
    return value if "://" in value else value.casefold()


def _passage_key(quote):
    # A shared label, date or isolated figure is weak evidence of copied reporting.
    text = normalized_text(quote)
    return text if sum(c.isalnum() for c in text) >= 24 else ""


def _reading_digest(source):
    fingerprint = getattr(source, "reading_fingerprint", None)
    return fingerprint.digest if fingerprint else ""


def whole_file_passages(scoped_anchors):
    """Fetch compact segment indexes only for the whole originals selected by this audience."""
    ids = {a.acquisition_id for a in scoped_anchors if a.kind == "file"}
    return dict(ReadingFingerprint.objects.filter(acquisition_id__in=ids).values_list("acquisition_id", "passages"))


def _mark_passage(buckets, key, anchor):
    members = buckets[key]
    members[anchor.acquisition_id] = min(members.get(anchor.acquisition_id, anchor.pk), anchor.pk)


def repeat_groups(scoped_acquisitions, anchors, assessments, *, whole_passages=None):
    """Group the caller's selection; source queries from scope preload reading fingerprints.

    Each group shares one direct match. Passage groups identify the actual matching anchors.
    Only IDs and reason codes can leave this function, including when used in shared reports.
    """
    anchors = list(anchors)
    selected = {a.acquisition_id for a in anchors}
    sources = {s.pk: s for s in scoped_acquisitions if s.pk in selected}
    if len(sources) < 2:
        return []
    anchors = [a for a in anchors if a.acquisition_id in sources]
    if whole_passages is None:
        whole_passages = whole_file_passages(anchors)
    groups = {reason: defaultdict(dict) for reason in REASON_LABELS}
    for s in sources.values():
        keys = {
            "identical_file": (s.sha256, s.size),
            "matching_text": _reading_digest(s),
            "declared_origin": _origin_key(assessments.get(s.pk, {}).get("origin", "")),
            "capture_series": s.series,
        }
        for reason, key in keys.items():
            if key:
                groups[reason][(s.investigation_id, key)][s.pk] = None
    for anchor in anchors:
        source = sources[anchor.acquisition_id]
        if anchor.kind == "file":
            digests = whole_passages.get(source.pk, ())
        else:
            passage = _passage_key(anchor.quote)
            if passage:
                _mark_passage(groups["shared_passage"], (source.investigation_id, passage), anchor)
            digests = passage_digests_v1([anchor.quote])
        for digest in digests:
            _mark_passage(groups["shared_text"], (source.investigation_id, digest), anchor)

    result = []
    matching_citations = {frozenset(m) for m in groups["shared_passage"].values() if len(m) > 1}
    for reason, buckets in groups.items():
        matches = []
        reported_segments = set()
        members_by_key = (buckets[k] for k in sorted(buckets)) if reason == "shared_text" else buckets.values()
        for members in members_by_key:
            if len(members) < 2:
                continue
            if reason == "matching_text" and len({sources[i].sha256 for i in members}) == 1:
                continue
            if reason == "shared_text":
                ids_key = frozenset(members)
                if ids_key in reported_segments or ids_key in matching_citations:
                    continue
                complete = {_reading_digest(sources[i]) for i in members}
                if (len({sources[i].sha256 for i in members}) == 1 or
                        (len(complete) == 1 and "" not in complete)):
                    continue
                reported_segments.add(ids_key)
            ids = sorted(members)
            group = {"reason": reason, "original_ids": ids}
            if reason in ("shared_text", "shared_passage"):
                group["anchor_ids"] = [members[i] for i in ids]
            matches.append(group)
        result.extend(sorted(matches, key=lambda g: (g["original_ids"], g.get("anchor_ids", []))))
    return result


def source_matches(source, investigation, user):
    """Find this original's direct matches in the readable investigation and return navigation details."""
    others = scope.originals(investigation, user).exclude(pk=source.pk)
    by_source = defaultdict(set)
    digest = _reading_digest(source)
    fingerprint = getattr(source, "reading_fingerprint", None)
    passage_overlap = Q(reading_fingerprint__passages__overlap=fingerprint.passages if fingerprint else [])
    conditions = Q(sha256=source.sha256, size=source.size) | Q(series=source.series)
    if digest:
        conditions |= Q(reading_fingerprint__digest=digest)
    candidates = others.filter(conditions | passage_overlap).annotate(overlap=passage_overlap)
    for other in candidates.values("pk", "sha256", "size", "series", "reading_fingerprint__digest", "overlap"):
        reasons = by_source[other["pk"]]
        if (source.sha256, source.size) == (other["sha256"], other["size"]):
            reasons.add("identical_file")
        elif digest and other["reading_fingerprint__digest"] == digest:
            reasons.add("matching_text")
        elif other["overlap"]:
            reasons.add("shared_text")
        if other["series"] == source.series:
            reasons.add("capture_series")

    assessment = getattr(source, "assessment", None)
    origin = _origin_key(assessment.origin) if assessment else ""
    if origin:
        labels = others.filter(assessment__origin__gt="").values_list("pk", "assessment__origin")
        for other_id, other_origin in labels.iterator():
            if _origin_key(other_origin) == origin:
                by_source[other_id].add("declared_origin")

    anchors = scope.source_anchors(investigation, user).filter(kind__in=("text", "csv"))
    quotes = anchors.filter(acquisition_id=source.pk).values_list("quote", flat=True).iterator()
    passages = {key for quote in quotes if (key := _passage_key(quote))}
    if passages:
        other_quotes = anchors.exclude(acquisition_id=source.pk).values_list("acquisition_id", "quote")
        for other_id, quote in other_quotes.iterator(chunk_size=256):
            if _passage_key(quote) in passages:
                by_source[other_id].add("shared_passage")

    rows = others.filter(pk__in=by_source).order_by("pk").values("id", "title", "filename", "version")
    return [{**row, "reasons": [reason for reason in REASON_LABELS if reason in by_source[row["id"]]]}
            for row in rows]
