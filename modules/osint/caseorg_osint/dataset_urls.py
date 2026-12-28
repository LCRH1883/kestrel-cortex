from django.urls import path

from . import dataset_api, dataset_entities

base = "investigations/<int:investigation_id>/datasets"
urlpatterns = [
    path(base, dataset_api.datasets),
    path(base + "/preview", dataset_api.preview),
    path(base + "/<int:dataset_id>", dataset_api.detail),
    path(base + "/<int:dataset_id>/entities", dataset_entities.add_records),
    path(base + "/<int:dataset_id>/rows/<int:number>/cite", dataset_api.cite),
]
