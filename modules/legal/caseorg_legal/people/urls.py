from django.urls import path

from . import api, api_binder, api_summary

urlpatterns = [
    path("people/across-cases", api.people_across_cases),
    path("proceedings/<slug:code>/case-roles", api.case_roles),
    path("proceedings/<slug:code>/case-roles/<int:role_id>", api.case_role_detail),
    path("proceedings/<slug:code>/people-summary", api_summary.people_summary),
    path("proceedings/<slug:code>/people/<int:party_id>/profile", api_summary.person_profile),
    path("proceedings/<slug:code>/people/<int:party_id>/why", api_summary.person_why),
    path("proceedings/<slug:code>/people/<int:party_id>/why/suggestion", api_summary.why_suggestion),
    path("proceedings/<slug:code>/people/<int:party_id>/binder", api_binder.person_binder),
]
