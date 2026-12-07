"""API routes for the extraction app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

V = "proceedings/<slug:code>/evidence/<str:label>/versions/<int:number>"

urlpatterns = [
    path(f"{V}/reader", api.reader),
    path(f"{V}/preview", api.preview),
    path("proceedings/<slug:code>/blocks/<int:block_id>", api.block_text),
]
