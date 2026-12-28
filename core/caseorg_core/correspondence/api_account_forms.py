"""Input checks for mail accounts, and how an account is shown. Raw secrets are never returned."""

import os

from rest_framework import serializers

from caseorg_core.cases.models import Proceeding

from .connectors import normalize_tags
from .connectors.base import ENV_VAR_RE
from .models import MailAccount


# ---------------------------------------------------------------- mail accounts


class MailAccountCreateForm(serializers.Serializer):
    proceeding = serializers.SlugRelatedField(
        slug_field="code", queryset=Proceeding.objects.all(), required=False, allow_null=True
    )
    name = serializers.CharField(max_length=200)
    kind = serializers.ChoiceField(choices=MailAccount.Kind.choices)
    host = serializers.CharField(required=False, allow_blank=True, max_length=255)
    port = serializers.IntegerField(required=False, min_value=1, max_value=65535, default=993)
    use_tls = serializers.BooleanField(required=False, default=True)
    username = serializers.CharField(required=False, allow_blank=True, max_length=320)
    secret_env_var = serializers.CharField(max_length=120, required=False, allow_blank=True)
    tenant_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_secret = serializers.CharField(required=False, write_only=True, allow_blank=True, max_length=2048)
    default_folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320, default="")
    allowed_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        default=list,
        max_length=100,
    )
    sent_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        default=list,
        max_length=100,
    )
    required_tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        default=list,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(
        choices=MailAccount.TagMatchMode.choices,
        required=False,
        default=MailAccount.TagMatchMode.ANY,
    )
    auto_apply_tags = serializers.BooleanField(required=False, default=True)
    auto_sync = serializers.BooleanField(required=False, default=False)
    custodian = serializers.CharField(required=False, allow_blank=True, max_length=200)
    enabled = serializers.BooleanField(required=False, default=True)

    def validate_secret_env_var(self, value: str) -> str:
        clean = value.strip()
        if clean and not ENV_VAR_RE.match(clean):
            raise serializers.ValidationError(
                "Must be an environment variable name (letters, digits, underscore; never a raw password or token)."
            )
        return clean

    def validate_allowed_folders(self, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    def validate_required_tags(self, value: list[str]) -> list[str]:
        return normalize_tags(value)

    def validate(self, attrs: dict) -> dict:
        kind = attrs.get("kind")
        host = (attrs.get("host") or "").strip()
        if attrs.get("client_secret") and (kind != MailAccount.Kind.MICROSOFT_GRAPH or attrs.get("secret_env_var")):
            raise serializers.ValidationError({"client_secret": "Use the client secret value for a Graph application connection."})
        if kind == MailAccount.Kind.IMAP and not attrs.get("secret_env_var"):
            raise serializers.ValidationError({"secret_env_var": "Set the IMAP password environment variable."})
        if attrs.get("auto_sync"):
            raise serializers.ValidationError({"auto_sync": "Connect Microsoft before enabling automatic sync."})
        if kind == MailAccount.Kind.IMAP and not host:
            raise serializers.ValidationError({"host": "Host is required for IMAP accounts (e.g. imap.gmail.com)."})
        if kind == MailAccount.Kind.MICROSOFT_GRAPH and not host:
            attrs["host"] = "graph.microsoft.com"
        if not (attrs.get("default_folder") or "").strip():
            attrs["default_folder"] = "Inbox" if kind == MailAccount.Kind.MICROSOFT_GRAPH else "INBOX"
        attrs["shared_mailbox"] = (attrs.get("shared_mailbox") or "").strip()
        attrs["sent_folders"] = _clean_sent_folders(kind, attrs.get("allowed_folders") or [], attrs.get("sent_folders") or [])
        return attrs


def _clean_sent_folders(kind: str, allowed: list[str], sent: list[str], *, strict: bool = True) -> list[str]:
    """Sent folders must be among the selected folders. IMAP with no selection allows any folder."""
    imap = kind != MailAccount.Kind.MICROSOFT_GRAPH
    norm = (lambda value: value.casefold()) if imap else (lambda value: value)
    chosen = {norm(folder) for folder in allowed}
    clean = list(dict.fromkeys(folder.strip() for folder in sent if folder.strip()))
    if imap and not allowed:
        return clean
    outside = [folder for folder in clean if norm(folder) not in chosen]
    if outside and strict:
        raise serializers.ValidationError({"sent_folders": "Mark only selected folders as sent mail."})
    return [folder for folder in clean if norm(folder) in chosen]


class MailAccountUpdateForm(serializers.Serializer):
    proceeding = serializers.SlugRelatedField(
        slug_field="code", queryset=Proceeding.objects.all(), required=False, allow_null=True
    )
    name = serializers.CharField(required=False, max_length=200)
    host = serializers.CharField(required=False, allow_blank=True, max_length=255)
    port = serializers.IntegerField(required=False, min_value=1, max_value=65535)
    use_tls = serializers.BooleanField(required=False)
    username = serializers.CharField(required=False, allow_blank=True, max_length=320)
    secret_env_var = serializers.CharField(required=False, max_length=120, allow_blank=True)
    tenant_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    client_secret = serializers.CharField(required=False, write_only=True, allow_blank=True, max_length=2048)
    default_folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320)
    allowed_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        max_length=100,
    )
    sent_folders = serializers.ListField(
        child=serializers.CharField(max_length=500),
        required=False,
        max_length=100,
    )
    required_tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(choices=MailAccount.TagMatchMode.choices, required=False)
    auto_apply_tags = serializers.BooleanField(required=False)
    auto_sync = serializers.BooleanField(required=False)
    custodian = serializers.CharField(required=False, allow_blank=True, max_length=200)
    enabled = serializers.BooleanField(required=False)

    def validate_secret_env_var(self, value: str) -> str:
        clean = value.strip()
        if clean and not ENV_VAR_RE.match(clean):
            raise serializers.ValidationError(
                "Must be an environment variable name (letters, digits, underscore; never a raw password or token)."
            )
        return clean

    def validate_allowed_folders(self, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    def validate_required_tags(self, value: list[str]) -> list[str]:
        return normalize_tags(value)

    def validate_shared_mailbox(self, value: str) -> str:
        return value.strip()


class MailAccountPreviewForm(serializers.Serializer):
    folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320)
    query = serializers.CharField(required=False, allow_blank=True, max_length=300)
    since = serializers.CharField(required=False, allow_blank=True, max_length=40)
    tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        default=list,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(choices=MailAccount.TagMatchMode.choices, required=False)
    hide_archived = serializers.BooleanField(required=False, default=False)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=200, default=50)
    cursor = serializers.CharField(required=False, allow_blank=True, max_length=16384)


class MailAccountImportForm(serializers.Serializer):
    folder = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shared_mailbox = serializers.CharField(required=False, allow_blank=True, max_length=320)
    tags = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        default=list,
        max_length=100,
    )
    tag_match_mode = serializers.ChoiceField(choices=MailAccount.TagMatchMode.choices, required=False)
    remote_ids = serializers.ListField(
        child=serializers.CharField(max_length=500),
        min_length=1,
        max_length=100,
    )


def _serialize_account(acc: MailAccount) -> dict:
    return {
        "id": acc.id,
        "name": acc.name,
        "kind": acc.kind,
        "kind_label": acc.get_kind_display(),
        "proceeding": acc.proceeding.code if acc.proceeding_id else None,
        "host": acc.host,
        "port": acc.port,
        "use_tls": acc.use_tls,
        "username": acc.username,
        "secret_env_var": acc.secret_env_var,
        "secret_configured": bool(acc.secret_env_var and os.environ.get(acc.secret_env_var)),
        "tenant_id": acc.tenant_id,
        "client_id": acc.client_id,
        "default_folder": acc.default_folder,
        "shared_mailbox": acc.shared_mailbox,
        "allowed_folders": acc.allowed_folders or [],
        "sent_folders": acc.sent_folders or [],
        "required_tags": acc.required_tags or [],
        "tag_match_mode": acc.tag_match_mode,
        "auto_apply_tags": acc.auto_apply_tags,
        "auto_sync": acc.auto_sync,
        "graph_connected": bool(acc.graph_tokens),
        "client_secret_configured": bool(acc.graph_client_secret),
        "custodian": acc.custodian,
        "enabled": acc.enabled,
        "archived_count": acc.archived_messages.count(),
        "created_at": acc.created_at,
        "updated_at": acc.updated_at,
        "sync_states": [
            {
                "folder": st.folder,
                "uidvalidity": st.uidvalidity,
                "last_uid": st.last_uid,
                "last_synced_at": st.last_synced_at,
                "last_error": st.last_error,
            }
            for st in acc.sync_states.all()
        ],
    }
