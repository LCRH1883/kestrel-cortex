"""Places and things routes, mounted under /api/ by config/urls.py (the cases app's other routes are listed there)."""

from django.urls import path

from . import api_things

urlpatterns = [
    path("proceedings/<slug:code>/things", api_things.things),
    path("proceedings/<slug:code>/things/<int:thing_id>", api_things.thing_detail),
    path("proceedings/<slug:code>/things/<int:thing_id>/merge", api_things.thing_merge),
    path("proceedings/<slug:code>/things/<int:thing_id>/merges", api_things.thing_merges),
    path("proceedings/<slug:code>/thing-merges/<int:merge_id>/undo", api_things.thing_merge_undo),
    path("proceedings/<slug:code>/events/<int:event_id>/things", api_things.event_things),
    path("proceedings/<slug:code>/event-things/<int:link_id>", api_things.event_thing_detail),
]
