from django.urls import include, path

from caseorg_core.cases import api as cases_api
from caseorg_core.platform import views as core_views
from caseorg_core.platform.time_zone import time_zone
from caseorg_core.documents import api as documents_api

api = [
    path("auth/session", core_views.session),
    path("auth/login", core_views.login_view),
    path("auth/logout", core_views.logout_view),
    path("health/live", core_views.live),
    path("meta", core_views.meta),
    path("time-zone", time_zone),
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
    path("settings/backups/<int:backup_id>", core_views.backups_delete_view),
    path("settings/updates", core_views.updates_status_view),
    path("proceedings", cases_api.proceedings),
    path("proceedings/<slug:code>", cases_api.proceeding_detail),
    path("proceedings/<slug:code>/parties", cases_api.proceeding_parties),
    path("proceedings/<slug:code>/claims", cases_api.proceeding_claims),
    path("proceedings/<slug:code>/claims/<str:local_id>/brief", cases_api.claim_brief),
    path("imports", documents_api.imports),
    path("proceedings/<slug:code>/evidence", documents_api.evidence_list),
    path("proceedings/<slug:code>/evidence/<str:label>", documents_api.evidence_detail),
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
    "caseorg_core.extraction",
    "caseorg_core.citations",
    "caseorg_legal.arguments",
    "caseorg_legal.binders",
    "caseorg_core.drafts",
    "caseorg_core.search",
    "caseorg_core.review",
    "caseorg_core.correspondence",
    "caseorg_core.chats",
    "caseorg_core.chronology",
    "caseorg_legal.authorities",
    "caseorg_legal.register",
    "caseorg_legal.applications",
    "caseorg_core.ai",
    "caseorg_core.tasks",
    "caseorg_legal.analysis",
    "caseorg_legal.research",
    "caseorg_legal.legislation",
    "caseorg_legal.lawcite",
]

urlpatterns = [path("api/", include(api))] + [path("api/", include(f"{app}.urls")) for app in FEATURE_APPS]
