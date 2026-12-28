from django.urls import path

from . import api

urlpatterns = [
    path("proceedings/<slug:code>/order-documents", api.order_documents),
    path("proceedings/<slug:code>/order-requirements", api.order_requirements),
    path("proceedings/<slug:code>/order-requirements/find", api.order_find),
    path("proceedings/<slug:code>/order-results/<int:det_id>/terms", api.term_add),
    path("proceedings/<slug:code>/order-terms/<int:term_id>", api.term_update),
    path("proceedings/<slug:code>/order-terms/<int:term_id>/create-task", api.term_create_task),
    path("proceedings/<slug:code>/applications", api.application_list),
    path("proceedings/<slug:code>/applications/<int:app_id>", api.application_detail),
    path("proceedings/<slug:code>/applications/<int:app_id>/requests", api.application_add_request),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/requests/<int:req_id>",
        api.application_update_request,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/requests/<int:req_id>/positions",
        api.request_upsert_position,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/materials",
        api.application_attach_material,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/materials/<int:mat_id>",
        api.application_remove_material,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/hearings",
        api.application_add_hearing,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/hearings/<int:hearing_id>",
        api.application_update_hearing,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/determinations",
        api.application_add_determination,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/determinations/<int:det_id>/terms",
        api.term_add,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/terms/<int:term_id>/create-task",
        api.term_create_task,
    ),
    path(
        "proceedings/<slug:code>/applications/<int:app_id>/terms/<int:term_id>",
        api.term_update,
    ),
]
