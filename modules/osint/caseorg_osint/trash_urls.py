from django.urls import path

from . import trash_api

urlpatterns = [
    path("investigations/<int:investigation_id>/trash", trash_api.trash_investigation),
    path("investigations/<int:investigation_id>/originals/<int:source_id>/trash", trash_api.trash_original),
    path("trash", trash_api.trash),
    path("trash/<str:kind>/<int:pk>", trash_api.trashed_item),
    path("trash/<str:kind>/<int:pk>/restore", trash_api.restore),
]
