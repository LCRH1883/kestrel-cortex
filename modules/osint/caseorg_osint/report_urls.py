from django.urls import path

from . import report_api


base = "investigations/<int:investigation_id>/"
urlpatterns = [
    path(base + "findings", report_api.findings),
    path(base + "findings/check-sources", report_api.check_sources),
    path(base + "findings/<int:finding_id>", report_api.edit_finding),
    path(base + "reports/preview", report_api.preview),
    path(base + "reports", report_api.reports),
    path(base + "reports/<int:revision_id>", report_api.frozen_report),
    path(base + "reports/<int:revision_id>/pdf", report_api.download),
]
