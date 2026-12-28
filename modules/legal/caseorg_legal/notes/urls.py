"""API routes for case notes, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

P = "proceedings/<slug:code>/notes"

urlpatterns = [
    path(P, api.notes),
    path(f"{P}/about", api.about),
    path(f"{P}/targets", api.targets),
    path(f"{P}/carry-over", api.carry_over),
    path(f"{P}/<int:note_id>", api.note_detail),
    path(f"{P}/<int:note_id>/links", api.note_links),
]
