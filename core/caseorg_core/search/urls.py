"""API routes for the search app, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

urlpatterns = [
    path("proceedings/<slug:code>/search", api.search),
    path("proceedings/<slug:code>/search/meaning-index", api.meaning_index),
]
