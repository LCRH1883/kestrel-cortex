from django.urls import path

from . import work_api


base = "investigations/<int:investigation_id>/work"
urlpatterns = [
    path(base, work_api.work),
    path(base + "/<int:item_id>", work_api.work_item),
]
