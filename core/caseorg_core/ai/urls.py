from django.urls import path

from . import agent_runs_api, agent_runtime_api, api, proposals_api

urlpatterns = [
    path("ai/profiles", api.profiles),
    path("ai/profiles/<int:profile_id>", api.profile_detail),
    path("ai/profiles/<int:profile_id>/probe", api.profile_probe),
    path("proceedings/<slug:code>/ai/questions", api.questions),
    path("proceedings/<slug:code>/ai/questions/<int:question_id>", api.question_detail),
    path("proceedings/<slug:code>/snippets", api.snippets),
    path("proceedings/<slug:code>/snippets/<int:snippet_id>/review", api.review_snippet),
    path("proceedings/<slug:code>/ai/reindex-embeddings", api.reindex_embeddings),
    path("ai/mcp-tokens", api.mcp_tokens),
    path("ai/mcp-tokens/<int:token_id>/revoke", api.revoke_mcp_token),
    path("ai/agents/registry", agent_runs_api.agents_registry),
    path("ai/agents/<slug:agent_id>/install", agent_runs_api.agent_install),
    path("ai/agents/<slug:agent_id>/login", agent_runs_api.agent_login),
    path("ai/agents/<slug:agent_id>/login/code", agent_runs_api.agent_login_code),
    path("ai/agents/<slug:agent_id>/login/cancel", agent_runs_api.agent_login_cancel),
    path("ai/agents/<slug:agent_id>/logout", agent_runs_api.agent_logout),
    path("proceedings/<slug:code>/ai/runs", agent_runs_api.agent_runs),
    path("proceedings/<slug:code>/ai/runs/<str:run_id>", agent_runs_api.agent_run_detail),
    path("proceedings/<slug:code>/ai/runs/<str:run_id>/cancel", agent_runs_api.agent_run_cancel),
    path("proceedings/<slug:code>/ai/privilege-overrides", agent_runs_api.privilege_overrides),
    path("proceedings/<slug:code>/ai/proposals", proposals_api.proposal_list),
    path("proceedings/<slug:code>/ai/proposals/<int:proposal_id>", proposals_api.proposal_detail),
    path("proceedings/<slug:code>/ai/proposals/<int:proposal_id>/accept", proposals_api.proposal_accept),
    path("proceedings/<slug:code>/ai/proposals/<int:proposal_id>/reject", proposals_api.proposal_reject),
    path("settings/ai-agents", agent_runtime_api.agent_runtime_settings_view),
    path("settings/ai-agents/cleanup", agent_runtime_api.agent_runtime_cleanup_view),
]

