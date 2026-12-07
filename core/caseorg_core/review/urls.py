"""API routes for the review app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

urlpatterns = [
    path("inbox", api.inbox),
    path("inbox/import", api.inbox_import),
    path("inbox/bulk", api.inbox_bulk),
    path("inbox/<int:acquisition_id>/assign", api.inbox_assign),
    path("inbox/<int:acquisition_id>/status", api.inbox_status),
    path("processing-jobs", api.processing_jobs),
    path("processing-jobs/<int:run_id>/retry", api.processing_retry),
    path("review-decisions", api.review_decisions),
    path("privilege-assessments", api.privilege_assessments),
    path("restrictions", api.restrictions),
    path("restrictions/<int:restriction_id>/lift", api.restriction_lift),
    path("items/<str:label>/review", api.item_review),
    path("items/<str:label>/tags", api.item_tags),
    path("items/<str:label>/tags/<int:item_tag_id>", api.item_tag_detail),
    path("tags", api.tags),
    path("tags/<int:tag_id>", api.tag_detail),
]
