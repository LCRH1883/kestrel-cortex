from django.urls import path

from . import wacz_api


imports = "investigations/<int:investigation_id>/wacz"
source = "investigations/<int:investigation_id>/originals/<int:source_id>/wacz"
urlpatterns = [
    path(imports + "/preview", wacz_api.archive_import, {"preview": True}),
    path(imports, wacz_api.archive_import),
    path(source, wacz_api.archive_record),
    path(source + "/pages/<int:number>", wacz_api.archive_record),
    path(source + "/pages/<int:number>/compare", wacz_api.archive_compare),
    path(source + "/pages/<int:number>/compare/findings", wacz_api.archive_change_finding),
]
