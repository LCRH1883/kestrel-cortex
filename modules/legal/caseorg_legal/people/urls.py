from django.urls import path

from . import api

urlpatterns = [
    path("people/across-cases", api.people_across_cases),
    path("proceedings/<slug:code>/case-roles", api.case_roles),
    path("proceedings/<slug:code>/case-roles/<int:role_id>", api.case_role_detail),
]
