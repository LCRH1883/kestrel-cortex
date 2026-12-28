"""API routes for the correspondence app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, api_custodian, api_evidence_emails, api_evidence_preview

P = "proceedings/<slug:code>/correspondence"

urlpatterns = [
    path("imports/mail-files", api.import_mail_files),
    path("correspondence/receipt-settings", api.receipt_settings),
    path("correspondence/accounts", api.mail_accounts),
    path("correspondence/accounts/<int:account_id>", api.mail_account_detail),
    path("correspondence/accounts/<int:account_id>/graph-sign-in", api.mail_account_graph_sign_in),
    path("correspondence/accounts/<int:account_id>/test", api.mail_account_test),
    path("correspondence/accounts/<int:account_id>/archived", api.mail_account_archived),
    path("correspondence/accounts/<int:account_id>/folders", api.mail_account_folders),
    path("correspondence/accounts/<int:account_id>/preview", api.mail_account_preview),
    path("correspondence/accounts/<int:account_id>/import", api.mail_account_import),
    path("correspondence/accounts/<int:account_id>/sync-all", api.mail_account_sync_all),
    path("correspondence/accounts/<int:account_id>/sync", api.mail_account_start_sync),
    path("correspondence/sync-runs", api.mail_sync_runs),
    path("correspondence/inbox-folders", api.outlook_inbox_folders),
    path("correspondence/inbox-columns", api.correspondence_inbox_columns),
    path("correspondence/inbox-messages/<int:acquisition_id>", api.correspondence_inbox_message),
    path("correspondence/inbox-messages/<int:acquisition_id>/html", api.correspondence_inbox_html),
    path("correspondence/inbox-messages/<int:acquisition_id>/parts/<str:path>", api.correspondence_inbox_part),
    path("correspondence/inbox-messages/<int:acquisition_id>/file", api.correspondence_inbox_file),
    path(f"{P}/accounts/<int:account_id>/import", api.mail_account_import),
    path(f"{P}/accounts/<int:account_id>/sync-all", api.mail_account_sync_all),
    path("proceedings/<slug:code>/evidence-emails/<str:label>/<int:version>/preview",
         api_evidence_preview.preview_attachment),
    path("proceedings/<slug:code>/evidence-emails", api_evidence_emails.evidence_emails),
    path("proceedings/<slug:code>/evidence-emails/<str:label>", api_evidence_emails.evidence_email),
    path(P, api.correspondence_list),
    path(f"{P}/<str:label>", api.correspondence_detail),
    path(f"{P}/<str:label>/evidence-status", api.correspondence_evidence_status),
    path(f"{P}/<str:label>/custodian", api_custodian.correspondence_custodian),
    path(f"{P}/<str:label>/headers", api.correspondence_headers),
    path(f"{P}/<str:label>/family", api.correspondence_family),
    path(f"{P}/<str:label>/conversation", api.correspondence_conversation),
    path(f"{P}/<str:label>/html", api.correspondence_html),
    path(f"{P}/<str:label>/parts/<str:path>/letter", api.attachment_letter),
    path(f"{P}/<str:label>/parts/<str:path>", api.correspondence_part),
]
