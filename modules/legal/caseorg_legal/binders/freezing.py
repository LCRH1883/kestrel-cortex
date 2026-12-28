"""Freezing an edition: its canonical manifest, the checks before it and the immutable result."""

from __future__ import annotations

import hashlib
import json

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit

from .models import Audience, BinderEdition, BinderLeaf
from .placements import _Scope, MappingError
from .court_use import sharing_problem
from .editions import _check_draft

MANIFEST_FORMAT = "case-organizer.binder-manifest/1"


# ------------------------------------------------------------------- freeze


def _canonical(data) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def build_manifest(edition: BinderEdition) -> dict:
    """Deterministic description of the print map: order, versions, blob hashes, pages, audience."""
    binder = edition.binder
    leaves = list(
        edition.leaves.select_related("version__evidence_item", "version__blob").order_by("volume", "leaf")
    )
    sources: dict[int, dict] = {}
    rows = []
    for leaf in leaves:
        row = {
            "volume": leaf.volume,
            "tab": leaf.tab,
            "leaf": leaf.leaf,
            "printed_label": leaf.printed_label,
            "kind": leaf.kind,
            "note": leaf.note,
            "evidence_label": None,
            "version": None,
            "version_id": None,
            "blob_sha256": None,
            "source_page": None,
        }
        if leaf.version is not None:
            v = leaf.version
            row.update({
                "evidence_label": v.evidence_item.label,
                "version": v.number,
                "version_id": v.id,
                "blob_sha256": v.blob.sha256,
                "source_page": leaf.source_page,
            })
            src = sources.setdefault(v.id, {
                "evidence_label": v.evidence_item.label, "version": v.number, "version_id": v.id,
                "blob_sha256": v.blob.sha256, "pages": [],
            })
            src["pages"].append(leaf.source_page)
        rows.append(row)
    placements = [
        {
            "volume": p.leaf.volume, "leaf": p.leaf.leaf, "version_id": p.version_id,
            "page_start": p.page_start, "page_end": p.page_end, "anchor_id": p.anchor_id,
        }
        for p in edition.placements.select_related("leaf").order_by("leaf__volume", "leaf__leaf", "page_start", "id")
    ]
    return {
        "format": MANIFEST_FORMAT,
        "proceeding": binder.proceeding.code,
        "binder": {"id": binder.id, "title": binder.title, "purpose": binder.purpose,
                   "hearing": binder.hearing, "audience": binder.audience},
        "edition": edition.number,
        "print_settings": edition.print_settings or {},
        "leaves": rows,
        "placements": placements,
        "sources": list(sources.values()),
    }


def manifest_sha256(manifest: dict) -> str:
    return hashlib.sha256(_canonical(manifest)).hexdigest()


def verify_for_freeze(edition: BinderEdition) -> list[str]:
    """Problems that block freezing; [] means the edition can be frozen."""
    proceeding = edition.binder.proceeding
    sc = _Scope(proceeding)
    problems = []
    leaves = list(edition.leaves.select_related("version__evidence_item"))
    if not leaves:
        problems.append("The edition has no leaves yet.")
    shareable = edition.binder.audience == Audience.SHAREABLE
    for leaf in leaves:
        if leaf.kind != BinderLeaf.Kind.SOURCE:
            continue
        where = f"volume {leaf.volume}, tab {leaf.tab}, leaf {leaf.leaf}"
        if not sc.version_visible(leaf.version):
            problems.append(f"{where}: the source is no longer available in {proceeding.code}.")
            continue
        if shareable:
            problem = sharing_problem(proceeding, leaf.version)
            if problem:
                problems.append(f"{where}: {problem}")
    return problems


# Activity-log actions of this module; their plain words are registered in apps.py.
AUDIT_EDITION_FROZEN = "binder.edition_frozen"
AUDIT_HEARING_PACK = "export.hearing_pack"


@transaction.atomic
def freeze(edition, user) -> BinderEdition:
    """Freeze an edition: verify it, store its deterministic manifest and hash, and lock it."""
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    problems = verify_for_freeze(edition)
    if problems:
        raise MappingError(" ".join(problems))
    manifest = build_manifest(edition)
    edition.manifest = manifest
    edition.manifest_sha256 = manifest_sha256(manifest)
    edition.status = BinderEdition.Status.FROZEN
    edition.frozen_at = timezone.now()
    edition.frozen_by = user
    edition.save()
    binder = edition.binder
    audit.record(user, AUDIT_EDITION_FROZEN, proceeding=binder.proceeding,
                 target=("binder edition", edition.id, f"{binder.title} ed. {edition.number}"),
                 detail={"binder": binder.id, "edition": edition.number, "audience": binder.audience,
                         "manifest_sha256": edition.manifest_sha256})
    return edition
