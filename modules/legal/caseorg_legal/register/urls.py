from django.urls import path

from . import api

urlpatterns = [
    path("document-types", api.document_types),
    path("proceedings/<slug:code>/documents", api.register_list),
    path("proceedings/<slug:code>/documents/sync-pleadings", api.register_sync_pleadings),
    path("proceedings/<slug:code>/documents/link-claim", api.link_paragraphs_claim),
    path("proceedings/<slug:code>/documents/match-response", api.match_response_view),
    path("proceedings/<slug:code>/documents/<int:family_id>", api.register_detail),
    path("proceedings/<slug:code>/documents/<int:family_id>/versions", api.register_add_version),
    path("proceedings/<slug:code>/documents/<int:family_id>/events", api.register_add_event),
    path("proceedings/<slug:code>/documents/<int:family_id>/compare", api.compare_versions),
    path("proceedings/<slug:code>/documents/<int:family_id>/compare/confirm", api.confirm_comparison),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs",
        api.version_paragraphs,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/paragraphs/detect",
        api.detect_version_paragraphs,
    ),
    path(
        "proceedings/<slug:code>/documents/<int:family_id>/versions/<int:version_id>/suggest-matches",
        api.suggest_version_matches_view,
    ),
    path("proceedings/<slug:code>/court-timeline", api.court_timeline_view),
    path("proceedings/<slug:code>/review-queue", api.review_queue_list),
    path("proceedings/<slug:code>/review-queue/<int:item_id>/resolve", api.review_queue_resolve),
]
