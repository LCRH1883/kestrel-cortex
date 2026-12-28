"""API routes for the authorities app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, api_cite, api_text

urlpatterns = [
    path("proceedings/<slug:code>/authorities", api.authorities),
    path("proceedings/<slug:code>/authorities/parse-reference", api.parse_reference),
    path("proceedings/<slug:code>/authorities/capture-preview", api.capture_preview),
    path("proceedings/<slug:code>/authorities/capture", api.capture),
    path("proceedings/<slug:code>/authorities/<int:authority_id>", api.authority_detail),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/text", api_text.authority_text),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/cite", api_cite.cite_from_text),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/quote-check", api_cite.quote_check),
    path("proceedings/<slug:code>/pinpoints/<int:pinpoint_id>/copy", api_cite.pinpoint_copy),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/case-notes", api.case_notes),
    path("proceedings/<slug:code>/authority-notes/<int:note_id>", api.authority_note_detail),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/pinpoints", api.pinpoints),
    path("proceedings/<slug:code>/pinpoints/<int:pinpoint_id>", api.pinpoint_detail),
    path("proceedings/<slug:code>/pinpoints/<int:pinpoint_id>/uses", api.pinpoint_uses),
    path("proceedings/<slug:code>/pinpoint-uses/<int:use_id>", api.pinpoint_use_detail),
]
