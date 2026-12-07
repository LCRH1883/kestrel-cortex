"""API routes for the correspondence app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

P = "proceedings/<slug:code>/correspondence"

urlpatterns = [
    path("imports/mail-files", api.import_mail_files),
    path("correspondence/accounts", api.mail_accounts),
    path("correspondence/accounts/<int:account_id>", api.mail_account_detail),
    path("correspondence/accounts/<int:account_id>/preview", api.mail_account_preview),
    path("correspondence/accounts/<int:account_id>/import", api.mail_account_import),
    path(f"{P}/accounts/<int:account_id>/import", api.mail_account_import),
    path(P, api.correspondence_list),
    path(f"{P}/<str:label>", api.correspondence_detail),
    path(f"{P}/<str:label>/headers", api.correspondence_headers),
    path(f"{P}/<str:label>/family", api.correspondence_family),
    path(f"{P}/<str:label>/conversation", api.correspondence_conversation),
    path(f"{P}/<str:label>/html", api.correspondence_html),
    path(f"{P}/<str:label>/parts/<str:path>", api.correspondence_part),
]
