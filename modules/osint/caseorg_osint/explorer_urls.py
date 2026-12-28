from django.urls import path

from . import explorer_api

base = "investigations/<int:investigation_id>/"
urlpatterns = [
    path("workspace-search", explorer_api.workspace_search),
    path(base + "search", explorer_api.search),
    path(base + "dashboard", explorer_api.dashboard),
    path(base + "originals/<int:source_id>/backlinks", explorer_api.backlinks),
]
