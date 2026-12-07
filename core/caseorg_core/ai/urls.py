from django.urls import path

from . import agent_runtime_api, api

urlpatterns = [
    path("ai/profiles", api.profiles),
    path("ai/profiles/<int:profile_id>", api.profile_detail),
    path("ai/profiles/<int:profile_id>/probe", api.profile_probe),
    path("proceedings/<slug:code>/ai/questions", api.questions),
    path("proceedings/<slug:code>/snippets", api.snippets),
    path("proceedings/<slug:code>/snippets/<int:snippet_id>/review", api.review_snippet),
    path("proceedings/<slug:code>/ai/reindex-embeddings", api.reindex_embeddings),
    path("ai/mcp-tokens", api.mcp_tokens),
    path("ai/mcp-tokens/<int:token_id>/revoke", api.revoke_mcp_token),
    path("settings/ai-agents", agent_runtime_api.agent_runtime_settings_view),
    path("settings/ai-agents/cleanup", agent_runtime_api.agent_runtime_cleanup_view),
]

