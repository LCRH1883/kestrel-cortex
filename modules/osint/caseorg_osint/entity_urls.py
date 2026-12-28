from django.urls import path

from . import entity_api

base = "investigations/<int:investigation_id>/entities"
detail = base + "/<int:entity_id>"
urlpatterns = [
    path(base, entity_api.entities),
    path(base + "/from-record", entity_api.from_record),
    path(detail, entity_api.detail),
    path(detail + "/matches", entity_api.match),
    path(detail + "/matches/<int:decision_id>/undo", entity_api.undo),
]
