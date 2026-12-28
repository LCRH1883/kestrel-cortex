from django.urls import path

from . import hypothesis_api


base = "investigations/<int:investigation_id>/hypotheses"
urlpatterns = [
    path(base, hypothesis_api.hypotheses),
    path(base + "/choices", hypothesis_api.choices),
    path(base + "/<int:hypothesis_id>", hypothesis_api.hypothesis),
]
