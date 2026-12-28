from django.urls import path

from .directory_api import sources


urlpatterns = [
    path("investigations/<int:investigation_id>/sources", sources),
]
