"""API routes for the research app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

urlpatterns = [
    path("research/settings", api.settings_view),
    path("research/coverage", api.coverage),
    path("proceedings/<slug:code>/research/search", api.search),
    path("proceedings/<slug:code>/research/document", api.document),
    path("proceedings/<slug:code>/research/save", api.save),
    path("proceedings/<slug:code>/research/authorities/<int:authority_id>/copy", api.decision_copy_view),
    path("proceedings/<slug:code>/research/proposals", api.proposal_list),
    path("proceedings/<slug:code>/research/proposals/count", api.proposal_count),
    path("proceedings/<slug:code>/research/proposals/<int:proposal_id>/accept", api.proposal_accept),
    path("proceedings/<slug:code>/research/proposals/<int:proposal_id>/reject", api.proposal_reject),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/treatment-check", api.treatment_check),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/treatment", api.treatment_view),
    path("proceedings/<slug:code>/authorities/<int:authority_id>/treatment/reviews", api.treatment_reviews),
]
