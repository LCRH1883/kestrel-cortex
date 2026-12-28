"""API routes for the arguments app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, api_linked, api_records

urlpatterns = [
    path("proceedings/<slug:code>/record-links", api_records.links),
    path("proceedings/<slug:code>/evidence-uses", api.evidence_uses),
    path("proceedings/<slug:code>/evidence/<str:label>/linked-cases", api_linked.evidence_in_linked_cases),
    path("proceedings/<slug:code>/linked-cases/<int:link_id>/evidence", api_linked.shared_evidence),
    path("proceedings/<slug:code>/evidence-uses/<int:use_id>", api.evidence_use_detail),
    path("proceedings/<slug:code>/claims/<str:local_id>/evidence-uses", api.claim_uses),
    path("proceedings/<slug:code>/arguments", api.arguments_list),
    path("proceedings/<slug:code>/arguments/<int:argument_id>", api.argument_detail),
    path("proceedings/<slug:code>/arguments/<int:argument_id>/evidence-options", api.argument_evidence_options),
    path("proceedings/<slug:code>/arguments/<int:argument_id>/evidence", api.argument_evidence),
    path("proceedings/<slug:code>/arguments/<int:argument_id>/evidence/<int:link_id>", api.argument_evidence_detail),
    path("proceedings/<slug:code>/claims/<str:local_id>/arguments", api.claim_arguments),
]
