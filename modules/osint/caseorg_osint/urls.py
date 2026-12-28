from django.urls import include, path

from . import processing, draft_api, workspace_review, audit, api, evidence_analysis, local_assistant, page_watch

urlpatterns = [
    path("investigations/<int:investigation_id>/jobs", processing.jobs),
    path("investigations/<int:investigation_id>/jobs/<int:job_id>", processing.detail),
    path("investigations/<int:investigation_id>/drafts", draft_api.drafts),
    path("investigations/<int:investigation_id>/review-claims", workspace_review.review),
    path("investigations/<int:investigation_id>/originals/<int:source_id>/integrity", evidence_analysis.integrity),
    path("investigations/<int:investigation_id>/suggestions", evidence_analysis.suggestions),
    path("investigations/<int:investigation_id>/audit", audit.history),
    path("audit", audit.history),
    path("investigations/<int:investigation_id>/citations/<int:anchor_id>/assist", local_assistant.assist),
    path("investigations/<int:investigation_id>/watches", page_watch.watches),
    path("investigations/<int:investigation_id>/watches/<int:source_id>", page_watch.change),
    path("investigation-templates", api.investigation_templates),
    path("investigations", api.investigations),
    path("investigations/<int:investigation_id>", api.investigation),
    path("", include("caseorg_osint.evidence_urls")),
    path("", include("caseorg_osint.browser_urls")),
    path("", include("caseorg_osint.wacz_urls")),
    path("", include("caseorg_osint.dataset_urls")),
    path("", include("caseorg_osint.entity_urls")),
    path("", include("caseorg_osint.repeat_urls")),
    path("", include("caseorg_osint.relationship_urls")),
    path("", include("caseorg_osint.timeline_urls")),
    path("", include("caseorg_osint.place_urls")),
    path("", include("caseorg_osint.report_urls")),
    path("", include("caseorg_osint.review_urls")),
    path("", include("caseorg_osint.work_urls")),
    path("", include("caseorg_osint.hypothesis_urls")),
    path("", include("caseorg_osint.profile_urls")),
    path("", include("caseorg_osint.explorer_urls")),
    path("", include("caseorg_osint.directory_urls")),
    path("", include("caseorg_osint.export_urls")),
    path("", include("caseorg_osint.trash_urls")),
]
for section, serializer, collection in (
    ("research", api.ResearchSerializer, "entries"),
    ("evidence", api.EvidenceReferenceSerializer, "evidence"),
):
    base = f"investigations/<int:investigation_id>/{section}"
    urlpatterns.extend([
        path(base, api.records, {"serializer": serializer, "collection": collection}),
        path(base + "/<int:record_id>", api.record, {"serializer": serializer}),
    ])
