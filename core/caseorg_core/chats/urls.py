"""API routes for chat exports, mounted under /api/ by config/urls.py."""

from django.urls import path

from . import api, api_anchors, api_timeline

P = "proceedings/<slug:code>/chats"

urlpatterns = [
    path("chats/profiles", api.chat_profiles),
    path("chats/import", api.import_chat_files),
    path("chats/import-path", api.import_chat_path),
    path("chats/import-folder", api.import_folder),
    path(P, api.chat_list),
    # Fixed words before <label>, so they never read as an evidence label.
    path(f"{P}/timeline", api_timeline.chat_timeline),
    path(f"{P}/timeline/search", api_timeline.chat_timeline_search),
    path(f"{P}/density", api_timeline.chat_density),
    path(f"{P}/views", api_timeline.timeline_views),
    path(f"{P}/views/<int:view_id>", api_timeline.timeline_view),
    path(f"{P}/<str:label>", api.chat_detail),
    path(f"{P}/<str:label>/messages", api.chat_messages),
    path(f"{P}/<str:label>/original", api.chat_original),
    path(f"{P}/<str:label>/settings", api.chat_settings),
    path(f"{P}/<str:label>/preview", api.chat_preview),
    path(f"{P}/<str:label>/clock", api_timeline.chat_clock),
    path(f"{P}/<str:label>/anchor", api_anchors.chat_anchor),
    path(f"{P}/<str:label>/annotations", api_anchors.chat_annotations),
]
