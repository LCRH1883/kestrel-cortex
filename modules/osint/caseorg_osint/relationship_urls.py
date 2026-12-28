from django.urls import path

from . import relationship_api, network_analysis


base = "investigations/<int:investigation_id>/relationships"
urlpatterns = [
    path(base + "/analysis", network_analysis.analyse),
    path(base, relationship_api.relationships),
    path(base + "/graph", relationship_api.graph),
    path(base + "/<int:relationship_id>", relationship_api.relationship),
]
