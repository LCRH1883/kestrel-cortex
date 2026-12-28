"""API routes for testimony (excerpts for court), mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

P = "proceedings/<slug:code>/testimony"

urlpatterns = [
    path(P + "/counts", api.counts),
    path(P + "/<int:transcript_id>/links", api.links),
    path(P + "/<int:transcript_id>/excerpts", api.excerpts),
    path(P + "/<int:transcript_id>/excerpts.csv", api.excerpts_csv),
    path(P + "/<int:transcript_id>/excerpts/import", api.excerpts_import),
    path(P + "/<int:transcript_id>/marked.pdf", api.marked_pdf),
    path(P + "/<int:transcript_id>/exhibits", api.exhibits),
    path(P + "/excerpts/<int:excerpt_id>", api.excerpt_detail),
]
