"""API routes for the drafts app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

P = "proceedings/<slug:code>/drafts"

urlpatterns = [
    path(P, api.drafts),
    path(f"{P}/from-source", api.from_source),
    path(f"{P}/backlinks", api.backlinks),
    path(f"{P}/<int:draft_id>", api.draft_detail),
    path(f"{P}/<int:draft_id>/content", api.draft_content),
    path(f"{P}/<int:draft_id>/citations", api.draft_citations),
    path(f"{P}/<int:draft_id>/citations/fix", api.fix_citation),
    path(f"{P}/<int:draft_id>/archive", api.draft_archive),
    path(f"{P}/<int:draft_id>/restore", api.draft_restore),
    path(f"{P}/<int:draft_id>/block-links", api.block_links),
    path(f"{P}/<int:draft_id>/block-links/<int:link_id>", api.block_link_detail),
    path(f"{P}/<int:draft_id>/export-pdf", api.export_pdf),
    path(f"{P}/<int:draft_id>/revisions", api.revisions),
    path(f"{P}/<int:draft_id>/revisions/<int:number>", api.revision_detail),
    path(f"{P}/<int:draft_id>/revisions/<int:number>/download", api.revision_download),
    path(f"{P}/<int:draft_id>/revisions/<int:number>/copy", api.revision_copy),
    path(f"{P}/<int:draft_id>/revisions/<int:number>/file", api.revision_file),
    path(f"{P}/<int:draft_id>/revisions/<int:number>/convert", api.revision_convert),
    path(f"{P}/<int:draft_id>/revisions/<int:number>/clean-copy", api.revision_clean_copy),
    path(f"{P}/<int:draft_id>/revisions/<int:number>/pdf", api.revision_pdf),
    path(f"{P}/<int:draft_id>/approvals", api.approvals),
]
