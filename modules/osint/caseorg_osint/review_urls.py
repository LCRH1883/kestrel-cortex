from django.urls import path

from . import flag_api, inbox_api, queue_api, review_alerts, search_api

base = "investigations/<int:investigation_id>/review"
urlpatterns = [
    path("review/alerts", review_alerts.alerts),
    path(base, search_api.overview),
    path(base + "/check", search_api.check),
    path(base + "/searches", search_api.save_search),
    path(base + "/searches/<int:search_id>", search_api.change_search),
    path(base + "/matches", inbox_api.matches),
    path(base + "/matches/<int:hit_id>", inbox_api.inspect_match),
    path(base + "/matches/<int:hit_id>/cite", inbox_api.cite),
    path(base + "/decisions", inbox_api.decide),
    path(base + "/queues", queue_api.queues),
    path(base + "/findings/<int:finding_id>", queue_api.review_finding),
    path(base + "/flags", flag_api.flags),
    path(base + "/flags/<int:flag_id>", flag_api.remove_flag),
]
