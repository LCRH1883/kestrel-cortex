from django.urls import path

from . import api

urlpatterns = [
    path("proceedings/<slug:code>/relief", api.relief_list),
    # Before the item route, so "reorder" isn't read as a relief ID.
    path("proceedings/<slug:code>/relief/reorder", api.relief_reorder),
    path("proceedings/<slug:code>/relief/<str:local_id>", api.relief_detail),
    path("proceedings/<slug:code>/relief/<str:local_id>/parties", api.relief_parties),
]
