"""What one search may read: the versions and newest READY runs documents.scope lets this proceeding see."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

from django.db.models import Case, F, JSONField, When

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.extraction.models import ExtractionRun, SourceBlock


# ------------------------------------------------------------------ scope


@dataclass
class Scope:
    proceeding: Proceeding
    items: dict[int, EvidenceItem] = field(default_factory=dict)
    versions: dict[int, DocumentVersion] = field(default_factory=dict)
    run_ids: list[int] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)
    # Chat messages out of the case scope (chats.services.case_scope): a ChatMessage queryset, or None.
    out_of_scope: object = None
    selection: object = None  # operators.Selection while a filter narrows the passages read
    passage_versions: dict[str, DocumentVersion] = field(default_factory=dict)  # result key -> version it came from
    narrowed: bool = False  # only one place's files are read (places.narrow)

    @cached_property
    def item_versions(self) -> dict[int, list[DocumentVersion]]:
        out: dict[int, list[DocumentVersion]] = {}
        for version in sorted(self.versions.values(), key=lambda v: v.number):
            out.setdefault(version.evidence_item_id, []).append(version)
        return out

    @classmethod
    def build(cls, proceeding: Proceeding) -> "Scope":
        sc = cls(proceeding)
        sc.items = {i.id: i for i in scope.visible_items(proceeding)}
        if sc.items:
            # Check each version's item and blob in one scoped query. Intersect the two reads
            # so a newly granted item cannot enter this request without an item record.
            versions = scope.all_visible_versions(proceeding).select_related("blob")
            sc.versions = {v.id: v for v in versions if v.evidence_item_id in sc.items}
            for version in sc.versions.values():
                version.evidence_item = sc.items[version.evidence_item_id]
        vids = list(sc.versions)
        sc.run_ids = list(current_run_ids(vids).values())
        from caseorg_core.chats.services import case_scope

        sc.out_of_scope = case_scope.out_messages(proceeding, version_ids=vids) if vids else None
        latest = dict(
            ExtractionRun.objects.filter(version_id__in=vids)
            .order_by("version_id", "-generation")
            .distinct("version_id")
            .values_list("version_id", "status")
        )
        processing = [v for v in vids if latest.get(v) in {ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING}]
        failed = [v for v in vids if latest.get(v) in {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW}]
        unsupported = [v for v in vids if latest.get(v) in {ExtractionRun.Status.UNSUPPORTED, None}]
        sc.coverage = {
            "visible_versions": len(vids),
            "searchable_versions": len(sc.run_ids),
            "processing": len(processing),
            "failed": len(failed),
            "not_searchable": len(unsupported),
            "processing_labels": sorted({sc.versions[v].evidence_item.label for v in processing}),
            "failed_labels": sorted({sc.versions[v].evidence_item.label for v in failed}),
        }
        return sc


# ------------------------------------------------------------------ evidence passages


def _blocks(sc: Scope):
    # Fetch cell offsets in the same query without loading page geometry for PDF hits.
    qs = (SourceBlock.objects.filter(run_id__in=sc.run_ids).select_related("run").defer("words", "geometry")
          .annotate(sheet_geometry=Case(When(block_type="sheet_row", then=F("geometry")), output_field=JSONField())))
    if sc.selection is not None and sc.selection.narrows:
        qs = sc.selection.narrow(qs)
    return qs if sc.out_of_scope is None else qs.exclude(pk__in=sc.out_of_scope.values("block_id"))


def _in_case_scope(sc: Scope, results: list[dict]) -> list[dict]:
    """Drop passages that are chat messages out of the case scope, however they were found."""
    if sc.out_of_scope is None:
        return results
    ids = {r["locator"].get("block_id") for r in results if r.get("kind") == "evidence_passage" and r.get("locator")}
    out = set(sc.out_of_scope.filter(block_id__in=[i for i in ids if i]).values_list("block_id", flat=True))
    return [r for r in results if not (r.get("kind") == "evidence_passage" and r.get("locator", {}).get("block_id") in out)]
