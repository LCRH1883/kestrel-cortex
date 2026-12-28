"""Shared review and persistence for changes supported by two immutable originals."""

from hashlib import sha256
import json

from django.http import Http404

from .reports import readable_findings
from .report_models import Finding, FindingCitation


def reviewed_choices(investigation, user, entries):
    # Return the actual report text when a previously added finding has been edited.
    # Bind the public selection key to that revision so a stale confirmation requires review.
    saved = readable_findings(investigation, user).filter(
        archive_change_key__in=[identity for identity, _ in entries],
    ).values_list("archive_change_key", "pk", "title", "body")
    existing = {key: (pk, title, body) for key, pk, title, body in saved}
    for identity, entry in entries:
        entry["finding_id"], entry["title"], entry["body"] = existing.get(identity, (None, entry["title"], entry["body"]))
        selected = json.dumps([identity, entry["title"], entry["body"]], separators=(",", ":")).encode()
        entry["key"] = sha256(selected).hexdigest()
        yield identity, entry


def preserve_choices(investigation, selected, pin_pair):
    """Save verified choices in request order while the caller holds the investigation lock."""
    ids = {identity: entry["finding_id"] for identity, entry in selected}
    pending = [Finding(investigation=investigation, archive_change_key=identity,
                       title=entry["title"], body=entry["body"])
               for identity, entry in selected if entry["finding_id"] is None]
    if pending:
        # A saved finding with an additional restricted citation is absent from readable_findings.
        keys = [row.archive_change_key for row in pending]
        if Finding.objects.filter(investigation=investigation, archive_change_key__in=keys).exists():
            raise Http404("A selected finding is unavailable.")
        saved = Finding.objects.bulk_create(pending)
        sides = (FindingCitation.CaptureSide.BASELINE, FindingCitation.CaptureSide.COMPARISON)
        FindingCitation.objects.bulk_create([
            FindingCitation(finding=row, anchor=anchor, role=FindingCitation.Role.SUPPORTS, capture_side=side)
            for row in saved for side, anchor in zip(sides, pin_pair(row.archive_change_key), strict=True)
        ])
        ids.update((row.archive_change_key, row.pk) for row in saved)
    return [ids[identity] for identity, _ in selected], bool(pending)
