"""API routes for the tasks app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

urlpatterns = [
    path("proceedings/<slug:code>/tasks", api.task_list),
    path("proceedings/<slug:code>/tasks/<int:task_id>", api.task_detail),
]

