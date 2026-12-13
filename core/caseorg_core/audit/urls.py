"""API routes for the activity log, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

urlpatterns = [
    path("settings/activity", api.activity),
    path("settings/activity/filters", api.activity_filters),
]
