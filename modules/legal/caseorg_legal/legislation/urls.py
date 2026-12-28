"""API routes for the legislation app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

urlpatterns = [
    path("legislation/status", api.status_view),
    path("legislation/import", api.import_view),
    path("legislation/check-update", api.check_update),
    path("legislation/instruments", api.instruments),
    path("legislation/instruments/<int:instrument_id>", api.instrument_detail),
    path("legislation/instruments/<int:instrument_id>/refresh", api.instrument_refresh),
    path("legislation/provinces/catalogue", api.province_catalogue),
    path("legislation/provinces/catalogue/refresh", api.province_catalogue_refresh),
    path("legislation/provinces/import", api.province_import),
    path("legislation/provinces/upload/preview", api.province_upload, {"preview": True}),
    path("legislation/provinces/upload", api.province_upload),
    path("legislation/sections/<int:section_id>", api.section_detail),
    path("proceedings/<slug:code>/legislation/search", api.search),
    path("proceedings/<slug:code>/legislation/sections/<int:section_id>/context", api.section_context),
    path("proceedings/<slug:code>/legislation/sections/<int:section_id>/notes", api.section_notes),
    path("proceedings/<slug:code>/legislation/notes/<int:note_id>", api.note_detail),
    path("proceedings/<slug:code>/legislation/sections/<int:section_id>/uses", api.section_uses),
    path("proceedings/<slug:code>/legislation/uses/<int:use_id>", api.use_detail),
]
