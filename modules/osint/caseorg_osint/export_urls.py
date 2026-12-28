from django.urls import path

from . import export_api


base = "investigations/<int:investigation_id>/exports/csv"
urlpatterns = [
    path(base, export_api.records),
    path(base + "/preview", export_api.preview),
    path(base + "/download", export_api.download, name="osint-csv-download"),
]
