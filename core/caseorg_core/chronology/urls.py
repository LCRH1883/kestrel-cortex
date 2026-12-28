"""API routes for the chronology app, mounted under /api/ by config/urls.py."""

from django.urls import path

from caseorg_core.platform import api_saved_views

from . import api, api_capture

urlpatterns = [
    path("proceedings/<slug:code>/chronology", api.chronology),
    path("proceedings/<slug:code>/events", api.events),
    path("proceedings/<slug:code>/events/recent", api_capture.recent_events),
    path("proceedings/<slug:code>/capture/prefill", api_capture.prefill),
    path("proceedings/<slug:code>/capture/people", api_capture.people),
    path("proceedings/<slug:code>/capture/new-name", api_capture.new_name),
    path("proceedings/<slug:code>/events/bulk", api.events_bulk),
    path("proceedings/<slug:code>/events/merge", api.events_merge),
    path("proceedings/<slug:code>/events/<int:event_id>/copy", api.event_copy),
    path("proceedings/<slug:code>/events/<int:event_id>", api.event_detail),
    path("proceedings/<slug:code>/events/<int:event_id>/accounts", api.event_accounts),
    path("proceedings/<slug:code>/events/<int:event_id>/roles", api.event_roles),
    path("proceedings/<slug:code>/events/<int:event_id>/relations", api.event_relations),
    path("proceedings/<slug:code>/events/<int:event_id>/claims", api.event_claims),
    path("proceedings/<slug:code>/events/<int:event_id>/share", api.event_share),
    path("proceedings/<slug:code>/event-accounts/<int:account_id>", api.account_detail),
    path("proceedings/<slug:code>/event-roles/<int:role_id>", api.role_detail),
    path("proceedings/<slug:code>/event-relations/<int:relation_id>", api.relation_detail),
    # Saved views of any list, keyed by surface (platform.saved_views); the events list registers "events".
    path("proceedings/<slug:code>/views/<slug:surface>", api_saved_views.saved_views),
    path("proceedings/<slug:code>/views/<slug:surface>/<int:view_id>", api_saved_views.saved_view),
]
