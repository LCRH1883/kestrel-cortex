"""API routes for productions, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import admissibility, api, redaction_api, schedule_api

P = "proceedings/<slug:code>/"

urlpatterns = [
    path(P + "evidence/<str:label>/admissibility", admissibility.records),
    path(P + "productions", api.productions),
    path(P + "productions/<int:production_id>", api.production_detail),
    path(P + "productions/<int:production_id>/editions", api.production_editions),
    path(P + "production-editions/<int:edition_id>", api.edition_detail),
    path(P + "production-editions/<int:edition_id>/entries", api.edition_entries),
    path(P + "production-editions/<int:edition_id>/entries/<int:entry_id>", api.edition_entry),
    path(P + "production-editions/<int:edition_id>/preflight", api.edition_preflight),
    path(P + "production-editions/<int:edition_id>/freeze", api.edition_freeze),
    path(P + "production-editions/<int:edition_id>/entries/<int:entry_id>/make-pdf", api.entry_make_pdf),
    path(P + "production-editions/<int:edition_id>/manifest", api.edition_manifest),
    path(P + "production-editions/<int:edition_id>/export/folder", api.edition_export_folder),
    path(P + "production-editions/<int:edition_id>/export/private-log", api.edition_export_private_log),
    path(P + "production-editions/<int:edition_id>/deliveries", api.edition_deliveries),
    path(P + "evidence/<str:label>/production-status", api.item_status),
    path(P + "evidence/<str:label>/redaction-confirmations", api.redaction_confirmations),
    path(P + "evidence/<str:label>/redaction-preview/<int:version>/<int:page>", redaction_api.preview_page),
    path(P + "evidence/<str:label>/redacted-copies", redaction_api.create_copy),
    # Draft privilege list (Form 22 Part 4).
    path(P + "privilege-schedules", schedule_api.schedules),
    path(P + "privilege-schedules/<int:schedule_id>", schedule_api.schedule_detail),
    path(P + "privilege-schedules/<int:schedule_id>/approve", schedule_api.schedule_approve),
    path(P + "privilege-schedules/<int:schedule_id>/rows/<int:row_id>", schedule_api.schedule_row),
    path(P + "privilege-schedules/<int:schedule_id>/rows/<int:row_id>/description",
         schedule_api.schedule_row_description),
    path(P + "privilege-schedules/<int:schedule_id>/export/<str:fmt>", schedule_api.schedule_export),
]
