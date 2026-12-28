from django.urls import path

from . import timeline_api


base = "investigations/<int:investigation_id>/timeline"
urlpatterns = [
    path(base, timeline_api.timeline),
    path(base + "/<int:event_id>", timeline_api.event),
]
