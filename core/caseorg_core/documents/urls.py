"""API routes for evidence links, numbering and storage, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import (
    api_details, api_file_problems, api_flags, api_links, api_media, api_numbering, api_saved_views, api_uses, api_volumes,
)

S = "settings/storage"

urlpatterns = [
    path("proceedings/<slug:code>/evidence/<str:label>/overview", api_uses.evidence_overview),
    path("proceedings/<slug:code>/evidence/<str:label>/links", api_links.link_evidence),
    path("proceedings/<slug:code>/evidence/<str:label>/links/<str:other_label>", api_links.evidence_link),
    path("proceedings/<slug:code>/evidence-flags", api_flags.evidence_flags),
    path("proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/transcript", api_media.version_transcript),
    path("proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/peaks", api_media.version_peaks),
    path("proceedings/<slug:code>/evidence/<str:label>/details", api_details.evidence_details),
    path("proceedings/<slug:code>/evidence/<str:label>/details/dismiss", api_details.dismiss_suggestion),
    path("proceedings/<slug:code>/evidence-details", api_details.bulk_details),
    path("proceedings/<slug:code>/evidence-placeholders", api_details.add_placeholder),
    path("proceedings/<slug:code>/evidence-views", api_saved_views.evidence_views),
    path("proceedings/<slug:code>/evidence-views/import", api_saved_views.import_evidence_views),
    path("proceedings/<slug:code>/evidence-views/<int:view_id>", api_saved_views.evidence_view),
    path("settings/diagnostics/files", api_file_problems.file_problem_list),
    path("settings/numbering", api_numbering.numbering_settings),
    path(S, api_volumes.storage),
    path(f"{S}/find", api_volumes.find_drives),
    path(f"{S}/drives", api_volumes.drives),
    path(f"{S}/drives/<int:volume_id>", api_volumes.drive_detail),
    path(f"{S}/evidence", api_volumes.storage_evidence),
    path(f"{S}/moves", api_volumes.storage_moves),
    path(f"{S}/moves/<int:job_id>/resume", api_volumes.storage_move_resume),
]
