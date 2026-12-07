"""Read-only admin for the request log.

Note: django.contrib.admin is not in INSTALLED_APPS at present, so this module
is inert until the admin site is enabled.
"""

from django.contrib import admin

from .models import AuthorityProposal, ResearchRequestLog, ResearchSettings


@admin.register(ResearchRequestLog)
class ResearchRequestLogAdmin(admin.ModelAdmin):
    list_display = ("at", "actor", "provider", "action", "query", "status_code", "result_count", "ok", "user",
                    "proceeding")
    list_filter = ("actor", "provider", "action", "ok")
    search_fields = ("query",)
    readonly_fields = [f.name for f in ResearchRequestLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ResearchSettings)
class ResearchSettingsAdmin(admin.ModelAdmin):
    list_display = ("a2aj_enabled", "ai_research_enabled", "updated_by", "updated_at")


@admin.register(AuthorityProposal)
class AuthorityProposalAdmin(admin.ModelAdmin):
    list_display = ("created_at", "proceeding", "citation", "status", "provider_name", "decided_at")
    list_filter = ("status",)
