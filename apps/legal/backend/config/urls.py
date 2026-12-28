from django.urls import include, path, re_path

from caseorg_core.ai import mcp_http
from caseorg_core.cases import api as cases_api
from caseorg_core.cases import api_parties as cases_parties_api
from caseorg_core.cases import api_merge as cases_merge_api
from caseorg_core.cases import api_people as cases_people_api
from caseorg_core.cases import api_groups as cases_groups_api
from caseorg_core.cases import api_links as cases_links_api
from caseorg_core.cases import api_trash as cases_trash_api
from caseorg_core.cases import api_claim_order as cases_claim_order_api
from caseorg_core.cases import api_people_csv as cases_people_csv_api
from caseorg_core.cases import api_stages as cases_stages_api
from caseorg_core.platform import api_protection, resilience, restore_api, server_updates, setup_views, spa, views as core_views
from caseorg_core.platform.list_preferences import list_preferences
from caseorg_core.platform.time_zone import date_format, time_zone
from caseorg_core.documents import api as documents_api
from caseorg_core.documents import api_trash as documents_api_trash

api = [
    path("setup", setup_views.setup_view),
    path("auth/session", core_views.session),
    path("settings/list-preferences", list_preferences),
    path("auth/login", core_views.login_view),
    path("auth/logout", core_views.logout_view),
    path("auth/activity", api_protection.activity),
    path("settings/sign-in-protection", api_protection.overview),
    path("settings/sign-in-protection/times", api_protection.times),
    path("settings/sign-in-protection/two-step/<slug:step>", api_protection.two_step_change),
    path("health/live", core_views.live),
    path("health/ready", resilience.ready),
    path("settings/diagnostics", core_views.diagnostics_view),
    path("settings/diagnostics/report", core_views.diagnostics_report_view),
    path("meta", core_views.meta),
    path("time-zone", time_zone),
    path("settings/date-format", date_format),
    path("health", core_views.health),
    path("settings/demo-data", core_views.demo_data_status_view),
    path("settings/demo-data/remove", core_views.demo_data_remove_view),
    path("settings/account", core_views.account_view),
    path("settings/account/username", core_views.account_change_username_view),
    path("settings/account/password", core_views.account_change_password_view),
    path("settings/backups", core_views.backups_list_view),
    path("settings/backups/schedule", core_views.backups_schedule_view),
    path("settings/backups/run", core_views.backups_run_view),
    path("settings/backups/<int:backup_id>/download", core_views.backups_download_view),
    path("settings/backups/<int:backup_id>/check", core_views.backups_check_view),
    path("settings/backups/<int:backup_id>", core_views.backups_delete_view),
    path("settings/backups/<int:backup_id>/restore/compare", restore_api.compare_view),
    path("settings/restore", restore_api.status_view),
    path("settings/restore/marks", restore_api.marks_view),
    path("settings/restore/cancel", restore_api.cancel_view),
    path("settings/restore/confirm", restore_api.confirm_view),
    path("settings/restore/seen", restore_api.seen_view),
    path("settings/diagnostics/damaged", restore_api.damaged_view),
    path("settings/updates", core_views.updates_status_view),
    path("settings/updates/server", server_updates.server_update),
    path("proceedings", cases_api.proceedings),
    path("case-trash", cases_trash_api.case_trash_list),
    path("case-trash/<slug:code>/restore", cases_trash_api.case_trash_restore),
    path("case-trash/<slug:code>/erase", cases_trash_api.case_trash_erase),
    path("proceedings/<slug:code>/move-to-trash", cases_trash_api.case_move_to_trash),
    path("proceedings/<slug:code>", cases_api.proceeding_detail),
    path("proceedings/<slug:code>/parties", cases_parties_api.proceeding_parties),
    path("proceedings/<slug:code>/parties/<int:pp_id>", cases_parties_api.party_detail),
    path("proceedings/<slug:code>/parties/<int:pp_id>/remove", cases_parties_api.party_remove),
    path("proceedings/<slug:code>/parties/<int:pp_id>/restore", cases_parties_api.party_restore),
    path("parties/similar", cases_parties_api.similar_parties),
    path("proceedings/<slug:code>/groups", cases_groups_api.proceeding_groups),
    path("proceedings/<slug:code>/groups/<int:group_id>", cases_groups_api.group_detail),
    path("proceedings/<slug:code>/linked-cases", cases_links_api.linked_cases),
    path("proceedings/<slug:code>/linked-cases/<int:link_id>", cases_links_api.linked_case_detail),
    path("people", cases_people_api.people),
    path("people/<int:party_id>", cases_people_api.person_detail),
    path("people/<int:party_id>/merge", cases_merge_api.person_merge),
    path("people/<int:party_id>/merges", cases_merge_api.person_merges),
    path("people/merges/<int:merge_id>/undo", cases_merge_api.merge_undo),
    path("people/<int:party_id>/identifiers", cases_people_api.identifiers),
    path("people/<int:party_id>/identifiers/<int:identifier_id>", cases_people_api.identifier_detail),
    path("people/<int:party_id>/addresses", cases_people_api.addresses),
    path("people/<int:party_id>/addresses/<int:address_id>", cases_people_api.address_detail),
    path("people/<int:party_id>/links", cases_people_api.links),
    path("people/<int:party_id>/links/<int:link_id>", cases_people_api.link_detail),
    path("proceedings/<slug:code>/claims", cases_api.proceeding_claims),
    path("proceedings/<slug:code>/claims/order", cases_claim_order_api.claims_order),
    path("case-stages", cases_stages_api.case_stages),
    path("case-stages/order", cases_stages_api.case_stages_order),
    path("case-stages/<int:stage_id>", cases_stages_api.case_stage_detail),
    path("proceedings/<slug:code>/stage", cases_stages_api.proceeding_stage),
    path("proceedings/<slug:code>/people.csv", cases_people_csv_api.export),
    path("proceedings/<slug:code>/people/import", cases_people_csv_api.import_people),
    path("proceedings/<slug:code>/claims/<str:local_id>/brief", cases_api.claim_brief),
    path("proceedings/<slug:code>/claims/<str:local_id>/parties", cases_groups_api.claim_parties),
    path("imports", documents_api.imports),
    path("proceedings/<slug:code>/evidence", documents_api.evidence_list),
    path("proceedings/<slug:code>/evidence/<str:label>", documents_api.evidence_detail),
    path("proceedings/<slug:code>/evidence/<str:label>/trash", documents_api_trash.evidence_trash),
    path("proceedings/<slug:code>/trash", documents_api_trash.trash_list),
    path("proceedings/<slug:code>/trash/<str:label>/restore", documents_api_trash.trash_restore),
    path("proceedings/<slug:code>/trash/<str:label>/erase", documents_api_trash.trash_erase),
    path("proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/file", documents_api.version_file),
    path("proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/text", documents_api.version_text),
    path(
        "proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/retry",
        documents_api.retry_extraction,
    ),
    path(
        "proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>/ocr",
        documents_api.ocr_extraction,
    ),
]

# Each feature app owns its routes in <app>/urls.py.
FEATURE_APPS = [
    "caseorg_core.documents",
    "caseorg_core.extraction",
    "caseorg_core.citations",
    "caseorg_legal.arguments",
    "caseorg_legal.notes",  # notes linked to any record (no models of its own)
    "caseorg_legal.binders",
    "caseorg_legal.production",
    "caseorg_core.drafts",
    "caseorg_core.search",
    "caseorg_core.review",
    "caseorg_core.correspondence",
    "caseorg_core.chats",
    "caseorg_core.transcripts",
    "caseorg_core.chronology",
    "caseorg_core.cases",  # places and things
    "caseorg_legal.authorities",
    "caseorg_legal.register",
    "caseorg_legal.applications",
    "caseorg_legal.court_calendar",
    "caseorg_legal.people",
    "caseorg_legal.relief",
    "caseorg_legal.intake",
    "caseorg_core.ai",
    "caseorg_core.tasks",
    "caseorg_legal.analysis",
    "caseorg_legal.research",
    "caseorg_legal.legislation",
    "caseorg_legal.lawcite",
    "caseorg_legal.testimony",
    "caseorg_core.audit",
    "caseorg_core.sync",
]

urlpatterns = (
    [path("mcp", mcp_http.mcp_endpoint), path("mcp/", mcp_http.mcp_endpoint), path("api/", include(api))]
    + [path("api/", include(f"{app}.urls")) for app in FEATURE_APPS]
    + [re_path(r"^(?!api(?:/|$)|mcp(?:/|$)|static(?:/|$))(?P<path>.*)$", spa.spa_index_view)]
)

# Never Django's error page: a plain JSON answer (503 while the database restarts) and a reference in the error log.
handler500 = "caseorg_core.platform.resilience.server_error"
