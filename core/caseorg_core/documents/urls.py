"""API routes for evidence links, numbering and storage, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api_links, api_numbering, api_saved_views, api_volumes

S = "settings/storage"

urlpatterns = [
    path("proceedings/<slug:code>/evidence/<str:label>/links", api_links.link_evidence),
    path("proceedings/<slug:code>/evidence/<str:label>/links/<str:other_label>", api_links.evidence_link),
    path("proceedings/<slug:code>/evidence-views", api_saved_views.evidence_views),
    path("proceedings/<slug:code>/evidence-views/import", api_saved_views.import_evidence_views),
    path("proceedings/<slug:code>/evidence-views/<int:view_id>", api_saved_views.evidence_view),
    path("settings/numbering", api_numbering.numbering_settings),
    path(S, api_volumes.storage),
    path(f"{S}/find", api_volumes.find_drives),
    path(f"{S}/drives", api_volumes.drives),
    path(f"{S}/drives/<int:volume_id>", api_volumes.drive_detail),
    path(f"{S}/evidence", api_volumes.storage_evidence),
    path(f"{S}/moves", api_volumes.storage_moves),
    path(f"{S}/moves/<int:job_id>/resume", api_volumes.storage_move_resume),
]
