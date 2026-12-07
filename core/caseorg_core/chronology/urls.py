"""API routes for the chronology app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

urlpatterns = [
    path("proceedings/<slug:code>/chronology", api.chronology),
    path("proceedings/<slug:code>/events", api.events),
    path("proceedings/<slug:code>/events/<int:event_id>", api.event_detail),
    path("proceedings/<slug:code>/events/<int:event_id>/accounts", api.event_accounts),
    path("proceedings/<slug:code>/events/<int:event_id>/roles", api.event_roles),
    path("proceedings/<slug:code>/events/<int:event_id>/relations", api.event_relations),
    path("proceedings/<slug:code>/events/<int:event_id>/claims", api.event_claims),
    path("proceedings/<slug:code>/events/<int:event_id>/share", api.event_share),
    path("proceedings/<slug:code>/event-accounts/<int:account_id>", api.account_detail),
    path("proceedings/<slug:code>/event-roles/<int:role_id>", api.role_detail),
    path("proceedings/<slug:code>/event-relations/<int:relation_id>", api.relation_detail),
]
