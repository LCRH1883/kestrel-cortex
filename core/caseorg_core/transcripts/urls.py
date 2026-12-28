"""API routes for transcripts, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api

P = "proceedings/<slug:code>/transcripts"

urlpatterns = [
    path(P, api.transcripts),
    path(P + "/upload", api.upload),
    path(P + "/check", api.check),
    path(P + "/mentions", api.mentions),
    path(P + "/<int:transcript_id>", api.transcript_detail),
    path(P + "/<int:transcript_id>/anchor", api.anchor),
    path(P + "/<int:transcript_id>/cites", api.cites),
    path(P + "/<int:transcript_id>/exhibits", api.exhibits),
]
