"""API routes for the citations app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, api_tags

urlpatterns = [
    path("proceedings/<slug:code>/anchors", api.anchors),
    path("proceedings/<slug:code>/anchors/<int:anchor_id>", api.anchor_detail),
    path("proceedings/<slug:code>/anchors/<int:anchor_id>/tags", api_tags.anchor_tags),
    path("proceedings/<slug:code>/anchor-tags/<int:tag_id>", api_tags.anchor_tag_detail),
    path(
        "proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/comments",
        api.version_comments,
    ),
    path(
        "proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/ocr-citation-review",
        api.ocr_citation_review_list,
    ),
    path(
        "proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/ocr-citation-review/<int:anchor_id>",
        api.ocr_citation_review_resolve,
    ),
    path("proceedings/<slug:code>/comments/<int:comment_id>", api.comment_detail),
    path("proceedings/<slug:code>/comments/<int:comment_id>/save-as-note", api.comment_save_as_note),
]
