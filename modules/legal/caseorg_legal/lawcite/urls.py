"""API routes for citations in drafts, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, memo_api

urlpatterns = [
    path("proceedings/<slug:code>/cite/format", api.cite_format),
    path("proceedings/<slug:code>/cite/search", api.cite_search),
    path("proceedings/<slug:code>/drafts/<int:draft_id>/authorities", api.draft_authorities),
    path("proceedings/<slug:code>/drafts/<int:draft_id>/authorities/insert", api.insert_authorities),
    path("proceedings/<slug:code>/claims/<str:local_id>/research-memo", memo_api.start),
    path("proceedings/<slug:code>/research-memo-runs", memo_api.runs),
    path("proceedings/<slug:code>/research-memo-runs/<int:run_id>", memo_api.run_detail),
    path("proceedings/<slug:code>/research-memo-runs/<int:run_id>/cancel", memo_api.run_cancel),
]
