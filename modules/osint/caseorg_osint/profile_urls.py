from django.urls import path

from . import profile_api

base = "investigations/<int:investigation_id>/entities/<int:entity_id>/attributes"
urlpatterns = [
    path(base, profile_api.attributes),
    path(base + "/<int:attribute_id>", profile_api.attribute),
]
