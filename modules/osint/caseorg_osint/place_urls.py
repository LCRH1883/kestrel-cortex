from django.urls import path

from . import place_api


base = "investigations/<int:investigation_id>/places"
urlpatterns = [
    path(base, place_api.places),
    path(base + "/spatial", place_api.spatial),
    path(base + "/<int:place_id>", place_api.place),
]
